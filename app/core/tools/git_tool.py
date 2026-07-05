import os
import subprocess
import shlex
from typing import Type, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class GitInput(BaseModel):
    command: str = Field(description="The git command to execute (e.g. 'status', 'pull', 'log -n 5', 'commit -m \"msg\"')")
    repo_url: Optional[str] = Field(None, description="Repository URL for 'clone' command")

class GitTool(BaseTool):
    name: str = "git_tool"
    description: str = "Useful for executing git commands (clone, status, pull, push, commit, etc) in a specified directory."
    args_schema: Type[BaseModel] = GitInput
    
    # Internal config
    working_dir: str = ""

    def _run(self, command: str, repo_url: Optional[str] = None) -> str:
        """Use the tool."""
        try:
            if not self.working_dir:
                return "Error: Git working directory is not configured."
                
            os.makedirs(self.working_dir, exist_ok=True)
            
            # Special handling for clone
            if command.strip().startswith("clone"):
                if not repo_url:
                    return "Error: repo_url is required for clone command."
                cmd_list = ["git", "clone", repo_url, "."]
            else:
                cmd_list = ["git"] + shlex.split(command)
                
            result = subprocess.run(
                cmd_list,
                cwd=self.working_dir,
                capture_output=True,
                text=True,
                timeout=30
            )
            
            output = result.stdout
            if result.stderr:
                output += f"\nSTDERR:\n{result.stderr}"
                
            if result.returncode != 0:
                return f"Git Error (Exit code {result.returncode}):\n{output}"
                
            return f"Success:\n{output}"
                
        except Exception as e:
            return f"Git Tool Error: {str(e)}"

class GitToolFactory(ToolFactoryBase):
    """Factory to create the Git tool based on JSON config."""
    
    def create_tool(self) -> BaseTool:
        working_dir = self.config.get("working_dir", "persistent/git_repo")
        
        tool = GitTool()
        tool.working_dir = working_dir
        return tool
