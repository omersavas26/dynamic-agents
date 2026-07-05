import docker
from typing import Type, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class DockerInput(BaseModel):
    action: str = Field(description="'list' to list containers, 'logs' to get logs.")
    container_name: Optional[str] = Field(None, description="Name or ID of container (required for 'logs').")

class DockerSocketManagerTool(BaseTool):
    name: str = "docker_socket_manager_tool"
    description: str = "Manage and read logs from docker containers. Requires docker socket access."
    args_schema: Type[BaseModel] = DockerInput
    
    socket_url: str = "unix://var/run/docker.sock"

    def _run(self, action: str, container_name: Optional[str] = None) -> str:
        try:
            client = docker.DockerClient(base_url=self.socket_url)
        except Exception as e:
            return f"Error connecting to Docker Daemon: {str(e)}"
            
        try:
            if action == "list":
                containers = client.containers.list(all=True)
                result = []
                for c in containers:
                    result.append(f"ID: {c.short_id} | Name: {c.name} | Status: {c.status}")
                return "\n".join(result) if result else "No containers found."
                
            elif action == "logs":
                if not container_name:
                    return "Error: container_name is required for 'logs' action."
                container = client.containers.get(container_name)
                logs = container.logs(tail=50).decode('utf-8')
                return f"Logs for {container_name}:\n{logs}"
                
            return f"Error: Unknown action '{action}'."
        except Exception as e:
            return f"Docker operation error: {str(e)}"

class DockerSocketManagerToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        tool = DockerSocketManagerTool()
        tool.socket_url = self.config.get("socket_url", "unix://var/run/docker.sock")
        return tool
