import json
import logging
from typing import Dict, Any, List
from langgraph.graph import StateGraph, END
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage

from .state import AgentState
from .memory_manager import MemoryManager
from .llms.base import LLMProviderBase
from .tools.base import ToolFactoryBase

logger = logging.getLogger("AgentGraph")
logger.setLevel(logging.DEBUG)

class AgentGraph:
    """Builds and runs the LangGraph state machine for the agent."""
    
    def __init__(self, agent_id: str, llm_provider: LLMProviderBase, tools: List[Any], memory_manager: MemoryManager, active_threads_dict: dict = None):
        self.agent_id = agent_id
        self.llm_provider = llm_provider
        self.tools = tools
        self.memory_manager = memory_manager
        self.active_threads_dict = active_threads_dict or {}
        
        # Bind tools to LLM if any exist
        if self.tools:
            self.llm_provider._llm = self.llm_provider.bind_tools(self.tools)
            
        self.graph = self._build_graph()

    def _build_graph(self):
        workflow = StateGraph(AgentState)
        
        workflow.add_node("agent", self._call_agent)
        workflow.add_node("action", self._execute_tools)
        
        workflow.set_entry_point("agent")
        
        # Conditional edge to route to tools, back to the agent (interrupt) or end
        workflow.add_conditional_edges(
            "agent",
            self._should_continue,
            {
                "continue": "action",
                "agent": "agent",
                "end": END
            }
        )
        
        workflow.add_edge("action", "agent")
        
        return workflow.compile()

    def _should_continue(self, state: AgentState):
        """Condition to determine if tools need to be executed."""
        messages = state["messages"]
        last_message = messages[-1]

        has_tool_calls = bool(getattr(last_message, 'tool_calls', None)) or bool(last_message.additional_kwargs.get("tool_calls"))

        # Tool calls must be answered with ToolMessages first, otherwise the LLM API
        # rejects the conversation; a pending interrupt is consumed by the next agent node.
        if has_tool_calls:
            return "continue"

        # Check if there is an interrupt message waiting
        thread_id = state.get("thread_id")
        if thread_id and thread_id in self.active_threads_dict:
            if self.active_threads_dict[thread_id].get("runtime_interrupt"):
                return "agent" # Re-evaluate instantly with the new message

        return "end"

    def _call_agent(self, state: AgentState):
        """Invokes the LLM."""
        messages = state["messages"]
        thread_id = state["thread_id"]
        
        # 1. Handle runtime interruption if exists
        interrupt_msg = None
        if thread_id in self.active_threads_dict:
            interrupt_msg = self.active_threads_dict[thread_id].get("runtime_interrupt")
            if interrupt_msg:
                self.active_threads_dict[thread_id]["runtime_interrupt"] = None

        # The interrupt message is returned as part of the node output (not appended
        # in-place) so it flows through the LangGraph channel and gets persisted.
        new_messages = []
        if interrupt_msg:
            interrupt_human = HumanMessage(content=f"[SYSTEM INTERRUPT]: {interrupt_msg}")
            new_messages.append(interrupt_human)
            messages = list(messages) + [interrupt_human]
            self.memory_manager.append_to_full_memory(f"Runtime interrupt received: {interrupt_msg}")

        # 2. Get prompt and context
        system_prompt = self.memory_manager.get_agent_prompt()
        context = self.memory_manager.get_context_for_llm()
        
        full_system_message = f"{system_prompt}\n\n{context}"
        
        # 3. Call LLM (using the raw underlying LLM to support LangGraph streaming/tool binding)
        # Note: In a full implementation, we'd use the `self.llm_provider.generate` but LangGraph
        # works best when invoking the bound model directly with the message list.
        logger.info(f"Thread [{thread_id}] invoking LLM...")
        if self.llm_provider._llm:
            response = self.llm_provider._llm.invoke([{"role": "system", "content": full_system_message}] + messages)
            logger.info(f"Thread [{thread_id}] received response from LLM.")
        else:
            logger.error(f"Thread [{thread_id}] LLM not configured properly.")
            response = AIMessage(content="Error: LLM not configured properly.")

        # Log LLM Call
        prompt_text = messages[-1].content if messages else ""
        
        # Extract tokens from usage_metadata or response_metadata
        tokens = 0
        if hasattr(response, 'usage_metadata') and response.usage_metadata:
            tokens = response.usage_metadata.get('total_tokens', 0)
        elif hasattr(response, 'response_metadata') and response.response_metadata:
            token_usage = response.response_metadata.get('token_usage', {})
            if isinstance(token_usage, dict):
                tokens = token_usage.get('total_tokens', 0)
                
        self.memory_manager.log_llm_call(
            thread_id,
            prompt_text,
            response.content if hasattr(response, 'content') else str(response),
            tokens
        )

        return {"messages": new_messages + [response]}

    def _execute_tools(self, state: AgentState):
        """Executes the requested tools."""
        messages = state["messages"]
        last_message = messages[-1]
        thread_id = state["thread_id"]
        
        tool_responses = []
        
        # Extract tool calls (LangChain specific)
        tool_calls = getattr(last_message, 'tool_calls', [])
        if not tool_calls and "tool_calls" in last_message.additional_kwargs:
            tool_calls = last_message.additional_kwargs["tool_calls"]
            
        # Tool execution map
        tool_map = {tool.name: tool for tool in self.tools}

        for action in tool_calls:
            # Handle different formats of tool_calls depending on LangChain version
            action_id = action.get("id") if isinstance(action, dict) else action.get("id", "unknown")
            func_name = action["function"]["name"] if "function" in action else action.get("name")
            args = action["function"]["arguments"] if "function" in action else action.get("args", "{}")
            
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except:
                    pass
            
            logger.info(f"Thread [{thread_id}] executing tool: {func_name}")
            self.memory_manager.append_to_full_memory(f"Executing tool: {func_name} with args: {args}")
            
            tool = tool_map.get(func_name)
            if tool:
                try:
                    import copy
                    # Race Condition Koruması
                    safe_tool = copy.copy(tool)
                    
                    # Define the interrupt checker
                    def check_interrupt():
                        if thread_id in self.active_threads_dict:
                            return bool(self.active_threads_dict[thread_id].get("runtime_interrupt"))
                        return False
                        
                    # Inject secure context if tool supports it (for isolation)
                    if hasattr(safe_tool, "set_context"):
                        safe_tool.set_context(
                            agent_id=state["agent_id"], 
                            thread_id=thread_id,
                            check_interrupt_callback=check_interrupt
                        )
                        
                    # Execute tool
                    result = safe_tool.invoke(args)
                    self.memory_manager.log_tool_call(thread_id, func_name, args, result)
                    self.memory_manager.append_to_full_memory(f"Tool {func_name} result: {result}")
                    
                    tool_responses.append(
                        ToolMessage(tool_call_id=action_id, name=func_name, content=str(result))
                    )
                except Exception as e:
                    error_msg = f"Error executing tool {func_name}: {str(e)}"
                    self.memory_manager.log_error(thread_id, error_msg)
                    tool_responses.append(
                        ToolMessage(tool_call_id=action_id, name=func_name, content=error_msg)
                    )
            else:
                tool_responses.append(
                    ToolMessage(tool_call_id=action_id, name=func_name, content=f"Error: Tool {func_name} not found.")
                )

        return {"messages": tool_responses}
