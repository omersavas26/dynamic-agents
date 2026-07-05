from typing import TypedDict, Annotated, Sequence
import operator
from langchain_core.messages import BaseMessage

class AgentState(TypedDict):
    """
    The state structure for the LangGraph state machine.
    This holds the messages (conversation history) and current execution context.
    """
    messages: Annotated[Sequence[BaseMessage], operator.add]
    thread_id: str
    agent_id: str
    next_step: str
    runtime_interrupt_message: str # Used for /triggerUpdate endpoint to inject messages
