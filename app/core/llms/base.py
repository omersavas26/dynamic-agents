from abc import ABC, abstractmethod
from typing import Dict, Any, List

class LLMProviderBase(ABC):
    """Polymorphic base class for all LLM providers."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.model_name = config.get("model_name", "default-model")
        self.endpoint = config.get("endpoint", "")
        
    @abstractmethod
    def generate(self, prompt: str, system_message: str = "", history: List[Dict[str, str]] = None) -> str:
        """Generates a response from the LLM."""
        pass

    @abstractmethod
    def bind_tools(self, tools: List[Any]) -> Any:
        """Binds LangChain/LangGraph tools to the LLM if supported."""
        pass
