import os
from typing import Dict, Any, List
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage, AIMessage

from .base import LLMProviderBase

class OpenAIProvider(LLMProviderBase):
    """OpenAI implementation of the LLM provider."""
    
    def __init__(self, config: Dict[str, Any]):
        super().__init__(config)
        api_key = config.get("api_key")
        if not api_key:
            api_key_env = config.get("api_key_env_var", "OPENAI_API_KEY")
            api_key = os.getenv(api_key_env)
        
        if not api_key:
            # We don't raise error immediately to allow lazy loading
            self._llm = None
        else:
            self._llm = ChatOpenAI(
                model=self.model_name,
                api_key=api_key,
                base_url=self.endpoint if self.endpoint else None,
                temperature=0.2
            )

    def generate(self, prompt: str, system_message: str = "", history: List[Dict[str, str]] = None) -> str:
        if not self._llm:
            raise ValueError("OpenAI API key is missing or invalid.")
            
        messages = []
        if system_message:
            messages.append(SystemMessage(content=system_message))
            
        if history:
            for msg in history:
                if msg.get("role") == "user":
                    messages.append(HumanMessage(content=msg.get("content")))
                elif msg.get("role") == "assistant":
                    messages.append(AIMessage(content=msg.get("content")))
                    
        messages.append(HumanMessage(content=prompt))
        
        response = self._llm.invoke(messages)
        return response.content

    def bind_tools(self, tools: List[Any]) -> Any:
        if not self._llm:
            raise ValueError("OpenAI API key is missing or invalid.")
        return self._llm.bind_tools(tools)
