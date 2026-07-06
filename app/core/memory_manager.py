import os
import json
from typing import Dict, Any, List
from datetime import datetime

class MemoryManager:
    """Manages file-based and JSON-based memory for agent threads."""
    
    def __init__(self, agent_id: str, thread_id: str = None):
        self.agent_id = agent_id
        self.thread_id = thread_id
        # In the real implementation, this path would be absolute or relative to project root
        self.agent_dir = os.path.join("agents", agent_id)
        self.memory_dir = os.path.join(self.agent_dir, "memory")
        self.agent_md_path = os.path.join(self.agent_dir, "agent.md")
        
        if thread_id:
            self.thread_dir = os.path.join(self.memory_dir, thread_id)
            os.makedirs(self.thread_dir, exist_ok=True)
            self.plan_md_path = os.path.join(self.thread_dir, "plan.md")
            self.summary_md_path = os.path.join(self.thread_dir, "summary_memory.md")
            self.full_memory_md_path = os.path.join(self.thread_dir, "memory.md")
        else:
            os.makedirs(self.memory_dir, exist_ok=True)
            self.plan_md_path = os.path.join(self.memory_dir, "plan.md")
            self.summary_md_path = os.path.join(self.memory_dir, "summary_memory.md")
            self.full_memory_md_path = os.path.join(self.memory_dir, "memory.md")

    def get_agent_prompt(self) -> str:
        if os.path.exists(self.agent_md_path):
            with open(self.agent_md_path, "r", encoding="utf-8") as f:
                return f.read()
        return "You are a helpful AI agent."

    def get_context_for_llm(self) -> str:
        """Returns the summary memory and plan for LLM context (saves tokens)."""
        context = ""
        if os.path.exists(self.summary_md_path):
            with open(self.summary_md_path, "r", encoding="utf-8") as f:
                context += f"## SUMMARY MEMORY\n{f.read()}\n\n"
                
        if os.path.exists(self.plan_md_path):
            with open(self.plan_md_path, "r", encoding="utf-8") as f:
                context += f"## PLAN\n{f.read()}\n\n"
                
        return context

    def append_to_full_memory(self, text: str):
        """Appends to the unlimited full memory file."""
        with open(self.full_memory_md_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now().isoformat()}] {text}")

    # JSON Thread Tracking
    def _get_thread_json_path(self, thread_id: str) -> str:
        if self.thread_id and thread_id == self.thread_id:
            return os.path.join(self.thread_dir, "details.json")
            
        thread_dir = os.path.join(self.memory_dir, thread_id)
        os.makedirs(thread_dir, exist_ok=True)
        return os.path.join(thread_dir, "details.json")

    def init_thread_json(self, thread_id: str, trigger_payload: Any):
        """Initializes tracking for a new thread."""
        path = self._get_thread_json_path(thread_id)
        data = {
            "thread_id": thread_id,
            "status": "starting",
            "created_at": datetime.now().isoformat(),
            "trigger_payload": trigger_payload,
            "state_transitions": [],
            "llm_calls": [],
            "tool_calls": [],
            "total_tokens": 0,
            "errors": []
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def update_thread_status(self, thread_id: str, status: str, reason: str = ""):
        """Updates the state/status of a thread (e.g., running, ended, failed)."""
        path = self._get_thread_json_path(thread_id)
        if os.path.exists(path):
            with open(path, "r+", encoding="utf-8") as f:
                data = json.load(f)
                old_status = data.get("status", "unknown")
                if old_status != status:
                    data["state_transitions"].append({
                        "timestamp": datetime.now().isoformat(),
                        "from": old_status,
                        "to": status,
                        "reason": reason if reason else f"Status changed to {status}"
                    })
                data["status"] = status
                f.seek(0)
                json.dump(data, f, indent=2)
                f.truncate()

    def log_llm_call(self, thread_id: str, prompt: str, response: str, tokens: int):
        path = self._get_thread_json_path(thread_id)
        if os.path.exists(path):
            with open(path, "r+", encoding="utf-8") as f:
                data = json.load(f)
                data["llm_calls"].append({
                    "timestamp": datetime.now().isoformat(),
                    "prompt": prompt,
                    "response": response,
                    "tokens": tokens
                })
                data["total_tokens"] += tokens
                f.seek(0)
                json.dump(data, f, indent=2)
                f.truncate()

    def log_tool_call(self, thread_id: str, tool_name: str, args: dict, result: Any):
        path = self._get_thread_json_path(thread_id)
        if os.path.exists(path):
            with open(path, "r+", encoding="utf-8") as f:
                data = json.load(f)
                data["tool_calls"].append({
                    "timestamp": datetime.now().isoformat(),
                    "tool": tool_name,
                    "args": args,
                    "result": result
                })
                f.seek(0)
                json.dump(data, f, indent=2)
                f.truncate()

    def log_error(self, thread_id: str, error_msg: str):
        path = self._get_thread_json_path(thread_id)
        if os.path.exists(path):
            with open(path, "r+", encoding="utf-8") as f:
                data = json.load(f)
                data["errors"].append({
                    "timestamp": datetime.now().isoformat(),
                    "error": error_msg
                })
                data["status"] = "failed"
                f.seek(0)
                json.dump(data, f, indent=2)
                f.truncate()

    def save_state(self, thread_id: str, state: dict):
        """Persists the LangChain state (including messages) to disk."""
        try:
            from langchain_core.messages import messages_to_dict
            path = self._get_thread_json_path(thread_id).replace("details.json", "state.json")
            state_copy = state.copy()
            if "messages" in state_copy:
                state_copy["messages"] = messages_to_dict(state_copy["messages"])
            with open(path, "w", encoding="utf-8") as f:
                json.dump(state_copy, f, indent=2)
        except Exception as e:
            pass

    def load_state(self, thread_id: str) -> dict:
        """Loads the LangChain state from disk if it exists."""
        try:
            from langchain_core.messages import messages_from_dict
            path = self._get_thread_json_path(thread_id).replace("details.json", "state.json")
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "messages" in data:
                    data["messages"] = messages_from_dict(data["messages"])
                return data
        except Exception as e:
            pass
        return None
