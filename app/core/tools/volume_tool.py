import os
from typing import Type, Optional, List
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class VolumeInput(BaseModel):
    action: str = Field(description="Action to perform: 'read', 'write', or 'list'.")
    file_name: Optional[str] = Field(None, description="The name of the file. Cannot contain '../'.")
    content: Optional[str] = Field(None, description="The content to write (only for 'write' action).")

class LocalIsolatedVolumeTool(BaseTool):
    name: str = "local_isolated_volume_tool"
    description: str = "Read, write or list files in your strictly isolated persistent directory."
    args_schema: Type[BaseModel] = VolumeInput
    
    agent_id: str = "unknown"
    thread_id: str = "unknown"
    base_persistent_dir: str = "persistent"

    def set_context(self, agent_id: str, thread_id: str, **kwargs):
        self.agent_id = agent_id
        self.thread_id = thread_id

    def _get_isolated_path(self) -> str:
        # e.g., app/persistent/test_ajani/thread_123/
        path = os.path.abspath(os.path.join(self.base_persistent_dir, self.agent_id, self.thread_id))
        os.makedirs(path, exist_ok=True)
        return path

    def _run(self, action: str, file_name: Optional[str] = None, content: Optional[str] = None) -> str:
        isolated_dir = self._get_isolated_path()
        
        if action == "list":
            files = os.listdir(isolated_dir)
            return f"Files in isolated volume: {files}"
            
        if not file_name:
            return "Error: file_name is required for read and write actions."
            
        # Security: Prevent path traversal
        target_path = os.path.abspath(os.path.join(isolated_dir, file_name))
        if not target_path.startswith(isolated_dir):
            return "SecurityException: Path traversal detected. Access denied."
            
        if action == "write":
            if content is None:
                return "Error: content is required for write action."
            with open(target_path, "w", encoding="utf-8") as f:
                f.write(content)
            return f"Successfully wrote to {file_name}"
            
        elif action == "read":
            if not os.path.exists(target_path):
                return f"Error: File {file_name} does not exist."
            with open(target_path, "r", encoding="utf-8") as f:
                return f.read()
                
        return f"Error: Unknown action '{action}'."

class LocalIsolatedVolumeToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        tool = LocalIsolatedVolumeTool()
        tool.base_persistent_dir = self.config.get("persistent_dir", "persistent")
        return tool
