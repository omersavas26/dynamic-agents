import os
import subprocess
import shlex
from typing import Type, Optional
from pydantic import BaseModel, Field
import logging
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

logger = logging.getLogger("GitTool")
logger.setLevel(logging.DEBUG)

class GitInput(BaseModel):
    command: str = Field(description="The git command to execute (e.g. 'status', 'pull', 'log -n 5', 'commit -m \"msg\"')")
    repo_url: Optional[str] = Field(None, description="Repository URL for 'clone' command")

class GitTool(BaseTool):
    name: str = "git_tool"
    description: str = "Useful for executing git commands (clone, status, pull, push, commit, etc) in a specified directory."
    args_schema: Type[BaseModel] = GitInput
    
    # Internal config
    default_repo_url: Optional[str] = None
    agent_id: str = "unknown"
    thread_id: str = "unknown"

    def set_context(self, agent_id: str, thread_id: str, **kwargs):
        self.agent_id = agent_id
        self.thread_id = thread_id

    def _get_isolated_path(self) -> str:
        path = os.path.abspath(os.path.join("agents", self.agent_id, "memory", self.thread_id, "workspace", "repo"))
        os.makedirs(path, exist_ok=True)
        return path

    def _run(self, command: str, repo_url: Optional[str] = None) -> str:
        """Use the tool."""
        git_token = os.getenv("GIT_TOKEN")

        def sanitize(text: str) -> str:
            return text.replace(git_token, "***") if git_token and text else text

        try:
            working_dir = self._get_isolated_path()
            logger.info(f"Executing Git command: {command} in {working_dir}")

            os.makedirs(working_dir, exist_ok=True)

            if command.strip().startswith("clone"):
                if not repo_url:
                    if self.default_repo_url:
                        repo_url = self.default_repo_url
                    else:
                        return "Error: repo_url is required for clone command."

                # Auto-inject token for Github/Gitlab if not present
                if git_token and "://" in repo_url and "@" not in repo_url:
                    parts = repo_url.split("://")
                    # Using oauth2:token pattern
                    repo_url = f"{parts[0]}://oauth2:{git_token}@{parts[1]}"
                    logger.debug("Injected GIT_TOKEN into clone URL securely.")

                cmd_list = ["git", "clone", repo_url, "."]
            else:
                cmd_list = ["git"] + shlex.split(command)

            logger.debug(f"Git Cmd: {[sanitize(c) for c in cmd_list]}")

            result = subprocess.run(
                cmd_list,
                cwd=working_dir,
                capture_output=True,
                text=True,
                timeout=60
            )

            output = sanitize(result.stdout)
            if result.stderr:
                output += f"\nSTDERR:\n{sanitize(result.stderr)}"

            if result.returncode != 0:
                logger.error(f"Git Error (Exit code {result.returncode}):\n{output}")
                return f"Git Error (Exit code {result.returncode}):\n{output}"

            logger.info(f"Git command succeeded. Output length: {len(output)}")
            return f"Success:\n{output}"

        except Exception as e:
            logger.error(f"Git Tool Error: {sanitize(str(e))}")
            return f"Git Tool Error: {sanitize(str(e))}"

class GitToolFactory(ToolFactoryBase):
    """Factory to create the Git tool based on JSON config."""
    
    def create_tool(self) -> BaseTool:
        tool = GitTool()
        tool.default_repo_url = self.config.get("default_repo_url")
        return tool
