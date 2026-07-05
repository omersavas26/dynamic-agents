from abc import ABC, abstractmethod
from typing import Dict, Any
from langchain_core.tools import BaseTool

class ToolFactoryBase(ABC):
    """
    Polymorphic base class for tool factories.
    Since LangChain BaseTool uses Pydantic which conflicts with normal ABC initialization,
    we use a Factory pattern to generate the actual LangChain tools from config.
    """
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config

    @abstractmethod
    def create_tool(self) -> BaseTool:
        """Instantiates and returns the LangChain compatible tool."""
        pass
