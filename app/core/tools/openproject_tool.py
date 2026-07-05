import os
from typing import Type, Optional, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class OpenProjectInput(BaseModel):
    query: str = Field(description="The query or action to perform on OpenProject.")
    task_id: Optional[str] = Field(None, description="Optional task ID if updating a specific task.")

class OpenProjectTool(BaseTool):
    name: str = "open_project_tool"
    description: str = "Useful for interacting with OpenProject (create, update, fetch tasks)."
    args_schema: Type[BaseModel] = OpenProjectInput
    
    # Internal config
    api_url: str = ""
    api_key: str = ""

    def _run(self, query: str, task_id: Optional[str] = None) -> str:
        """Use the tool."""
        # Simulated API call for architecture setup
        if not self.api_key:
            return "Error: OpenProject API Key is missing."
            
        return f"Simulated OpenProject action executed for query: '{query}'. Task ID: {task_id}. URL: {self.api_url}"

class OpenProjectToolFactory(ToolFactoryBase):
    """Factory to create the OpenProject tool based on JSON config."""
    
    def create_tool(self) -> BaseTool:
        url = self.config.get("url", "http://localhost:8080")
        
        api_key = self.config.get("api_key")
        if not api_key:
            api_key_env = self.config.get("api_key_env_var", "OPENPROJECT_API_KEY")
            api_key = os.getenv(api_key_env, "")
        
        tool = OpenProjectTool()
        tool.api_url = url
        tool.api_key = api_key
        return tool
