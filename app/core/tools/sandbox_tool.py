import os
import subprocess
from typing import Type
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class SandboxInput(BaseModel):
    script_content: str = Field(description="The Python code to execute.")

class SubprocessPythonSandboxTool(BaseTool):
    name: str = "subprocess_python_sandbox_tool"
    description: str = "Executes Python code in an isolated directory. The code can write/read files locally."
    args_schema: Type[BaseModel] = SandboxInput
    
    agent_id: str = "unknown"
    thread_id: str = "unknown"
    base_persistent_dir: str = "persistent"
    timeout_seconds: int = 15

    def set_context(self, agent_id: str, thread_id: str, check_interrupt_callback=None):
        self.agent_id = agent_id
        self.thread_id = thread_id
        object.__setattr__(self, 'check_interrupt_callback', check_interrupt_callback)

    def _get_isolated_path(self) -> str:
        path = os.path.abspath(os.path.join(self.base_persistent_dir, self.agent_id, self.thread_id))
        os.makedirs(path, exist_ok=True)
        return path

    def _run(self, script_content: str) -> str:
        isolated_dir = self._get_isolated_path()
        import time
        timestamp = int(time.time() * 1000)
        script_name = f"sandbox_script_{timestamp}.py"
        script_path = os.path.join(isolated_dir, script_name)
        
        with open(script_path, "w", encoding="utf-8") as f:
            f.write(script_content)
            
        try:
            # Run the python script in the isolated directory using Popen for interrupt polling
            process = subprocess.Popen(
                ["python", script_name],
                cwd=isolated_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            
            start_time = time.time()
            
            while process.poll() is None:
                # Check if we got an interrupt message from the user
                if hasattr(self, 'check_interrupt_callback') and self.check_interrupt_callback and self.check_interrupt_callback():
                    process.terminate()
                    return "Execution interrupted by user message."
                    
                if time.time() - start_time > self.timeout_seconds:
                    process.terminate()
                    return f"Error: Script execution timed out after {self.timeout_seconds} seconds."
                    
                time.sleep(0.1)
                
            out, err = process.communicate()
            
            output = out
            if err:
                output += f"\nSTDERR:\n{err}"
                
            return f"Execution completed. Output:\n{output}"
            
        except Exception as e:
            return f"Error executing script: {str(e)}"

class SubprocessPythonSandboxToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        tool = SubprocessPythonSandboxTool()
        tool.base_persistent_dir = self.config.get("persistent_dir", "persistent")
        tool.timeout_seconds = self.config.get("timeout", 15)
        return tool
