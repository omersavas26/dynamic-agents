import threading
import uuid
import traceback
from typing import Dict, Any

from .memory_manager import MemoryManager
from .graph import AgentGraph
from .state import AgentState
from langchain_core.messages import HumanMessage

class Orchestrator:
    """Manages OS-level threads and execution of agent graphs."""
    
    def __init__(self):
        # Keeps track of running graphs and states
        self.active_threads: Dict[str, dict] = {}
        
    def execute_agent_async(self, agent_id: str, trigger_payload: Any, llm_provider, tools, max_steps: int = 25):
        """Starts a new OS thread to execute the agent."""
        thread_id = str(uuid.uuid4())
        
        # Init tracking synchronously BEFORE returning
        memory_manager = MemoryManager(agent_id, thread_id)
        memory_manager.init_thread_json(thread_id, trigger_payload)
        
        # Start the background thread
        os_thread = threading.Thread(
            target=self._run_graph_wrapper,
            args=(thread_id, agent_id, trigger_payload, llm_provider, tools, max_steps),
            daemon=True
        )
        
        self.active_threads[thread_id] = {
            "agent_id": agent_id,
            "status": "starting",
            "os_thread": os_thread,
            "runtime_interrupt": None
        }
        
        os_thread.start()
        return thread_id

    def inject_runtime_message(self, thread_id: str, message: str) -> str:
        """Injects a message into a running thread or returns ended."""
        if thread_id in self.active_threads:
            if self.active_threads[thread_id]["status"] == "running":
                self.active_threads[thread_id]["runtime_interrupt"] = message
                return "injected"
            elif self.active_threads[thread_id]["status"] == "ended":
                return "ended"
        return "not_found"

    def resume_agent_async(self, thread_id: str, message: str, llm_provider, tools, max_steps: int = 25):
        """Resumes an ended thread by spawning a new OS thread."""
        old_state = self.active_threads[thread_id].get("state")
        if not old_state:
            return False
            
        agent_id = self.active_threads[thread_id]["agent_id"]
        
        os_thread = threading.Thread(
            target=self._resume_graph_wrapper,
            args=(thread_id, agent_id, message, llm_provider, tools, max_steps, old_state),
            daemon=True
        )
        
        self.active_threads[thread_id]["status"] = "resuming"
        self.active_threads[thread_id]["os_thread"] = os_thread
        self.active_threads[thread_id]["runtime_interrupt"] = None
        
        os_thread.start()
        return True

    def _run_graph_wrapper(self, thread_id: str, agent_id: str, trigger_payload: Any, llm_provider, tools, max_steps: int):
        """The actual function that runs inside the OS thread with Global Exception Catching."""
        memory_manager = MemoryManager(agent_id, thread_id)
        
        try:
            # Update status to running
            memory_manager.update_thread_status(thread_id, "running")
            self.active_threads[thread_id]["status"] = "running"
            
            # Setup State
            initial_message = str(trigger_payload)
            memory_manager.append_to_full_memory(f"TRIGGER RECEIVED: {initial_message}")
            
            state = {
                "messages": [HumanMessage(content=initial_message)],
                "thread_id": thread_id,
                "agent_id": agent_id,
                "runtime_interrupt_message": ""
            }
            
            # Build and run graph
            agent_graph = AgentGraph(agent_id, llm_provider, tools, memory_manager, self.active_threads)
            
            # Run the LangGraph execution loop
            # We use an explicit loop to be able to inject runtime interrupts between steps
            app = agent_graph.graph
            
            for output in app.stream(state, config={"recursion_limit": max_steps}):
                # Capture the state updates to persist them
                for node_name, node_output in output.items():
                    if "messages" in node_output:
                        state["messages"].extend(node_output["messages"])
            
            # Success
            self.active_threads[thread_id]["state"] = state
            memory_manager.update_thread_status(thread_id, "ended")
            self.active_threads[thread_id]["status"] = "ended"
            
        except Exception as e:
            # GLOBAL EXCEPTION CATCHING
            error_trace = traceback.format_exc()
            print(f"CRITICAL ERROR in Thread {thread_id}:\n{error_trace}")
            memory_manager.log_error(thread_id, error_trace)
            self.active_threads[thread_id]["status"] = "failed"

    def _resume_graph_wrapper(self, thread_id: str, agent_id: str, message: str, llm_provider, tools, max_steps: int, state: dict):
        """Resumes the graph execution from the previous state."""
        memory_manager = MemoryManager(agent_id, thread_id)
        
        try:
            memory_manager.update_thread_status(thread_id, "resumed")
            self.active_threads[thread_id]["status"] = "running"
            
            # Inject new message into state
            state["messages"].append(HumanMessage(content=f"[SYSTEM RESUME]: {message}"))
            memory_manager.append_to_full_memory(f"THREAD RESUMED WITH MESSAGE: {message}")
            
            agent_graph = AgentGraph(agent_id, llm_provider, tools, memory_manager, self.active_threads)
            app = agent_graph.graph
            
            for output in app.stream(state, config={"recursion_limit": max_steps}):
                for node_name, node_output in output.items():
                    if "messages" in node_output:
                        state["messages"].extend(node_output["messages"])
                        
                if self.active_threads[thread_id]["runtime_interrupt"]:
                    pass
            
            self.active_threads[thread_id]["state"] = state
            memory_manager.update_thread_status(thread_id, "ended")
            self.active_threads[thread_id]["status"] = "ended"
            
        except Exception as e:
            error_trace = traceback.format_exc()
            print(f"CRITICAL ERROR in Resumed Thread {thread_id}:\n{error_trace}")
            memory_manager.log_error(thread_id, error_trace)
            self.active_threads[thread_id]["status"] = "failed"
