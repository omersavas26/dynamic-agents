import os
import json
import logging
import tempfile
import threading
import traceback
from typing import Dict, Any, List
from datetime import datetime

logger = logging.getLogger("MemoryManager")
logger.setLevel(logging.DEBUG)

_locks_guard = threading.Lock()
_path_locks: Dict[str, threading.Lock] = {}


def _get_path_lock(path: str) -> threading.Lock:
    key = os.path.abspath(path)
    with _locks_guard:
        if key not in _path_locks:
            _path_locks[key] = threading.Lock()
        return _path_locks[key]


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
        """Returns the summary memory and plan for LLM context (saves tokens).

        These files are optional: they are only present if the operator (or a
        future summarization step) created them under the thread directory.
        """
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
        with _get_path_lock(self.full_memory_md_path):
            with open(self.full_memory_md_path, "a", encoding="utf-8") as f:
                f.write(f"\n[{datetime.now().isoformat()}] {text}")

    # JSON Thread Tracking
    def _get_thread_json_path(self, thread_id: str) -> str:
        if self.thread_id and thread_id == self.thread_id:
            return os.path.join(self.thread_dir, "details.json")

        thread_dir = os.path.join(self.memory_dir, thread_id)
        os.makedirs(thread_dir, exist_ok=True)
        return os.path.join(thread_dir, "details.json")

    def _write_json_atomic(self, path: str, data: dict):
        """Writes JSON via a temp file + os.replace so readers never see partial content."""
        dir_name = os.path.dirname(path) or "."
        fd, tmp_path = tempfile.mkstemp(dir=dir_name, prefix=".tmp_", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp_path, path)
        except Exception:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
            raise

    def _update_json(self, path: str, mutator):
        """Serialized read-modify-write for concurrent writers on the same file."""
        with _get_path_lock(path):
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            mutator(data)
            self._write_json_atomic(path, data)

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
        with _get_path_lock(path):
            self._write_json_atomic(path, data)

    def update_thread_status(self, thread_id: str, status: str, reason: str = ""):
        """Updates the state/status of a thread (e.g., running, ended, failed)."""
        def mutate(data):
            old_status = data.get("status", "unknown")
            if old_status != status:
                data["state_transitions"].append({
                    "timestamp": datetime.now().isoformat(),
                    "from": old_status,
                    "to": status,
                    "reason": reason if reason else f"Status changed to {status}"
                })
            data["status"] = status
        self._update_json(self._get_thread_json_path(thread_id), mutate)

    def log_llm_call(self, thread_id: str, prompt: str, response: str, tokens: int):
        def mutate(data):
            data["llm_calls"].append({
                "timestamp": datetime.now().isoformat(),
                "prompt": prompt,
                "response": response,
                "tokens": tokens
            })
            data["total_tokens"] += tokens
        self._update_json(self._get_thread_json_path(thread_id), mutate)

    def log_tool_call(self, thread_id: str, tool_name: str, args: dict, result: Any):
        def mutate(data):
            data["tool_calls"].append({
                "timestamp": datetime.now().isoformat(),
                "tool": tool_name,
                "args": args,
                "result": result
            })
        self._update_json(self._get_thread_json_path(thread_id), mutate)

    def log_error(self, thread_id: str, error_msg: str, mark_failed: bool = True):
        def mutate(data):
            data["errors"].append({
                "timestamp": datetime.now().isoformat(),
                "error": error_msg
            })
            if mark_failed:
                data["status"] = "failed"
        self._update_json(self._get_thread_json_path(thread_id), mutate)

    def save_state(self, thread_id: str, state: dict) -> bool:
        """Persists the LangChain state (including messages) to disk."""
        try:
            from langchain_core.messages import messages_to_dict
            path = self._get_thread_json_path(thread_id).replace("details.json", "state.json")
            state_copy = state.copy()
            if "messages" in state_copy:
                state_copy["messages"] = messages_to_dict(state_copy["messages"])
            with _get_path_lock(path):
                self._write_json_atomic(path, state_copy)
            return True
        except Exception:
            logger.error(f"Failed to persist state.json for thread {thread_id}", exc_info=True)
            try:
                self.log_error(thread_id, f"save_state failed: {traceback.format_exc()}", mark_failed=False)
            except Exception:
                logger.error(f"Could not record save_state failure in details.json for thread {thread_id}", exc_info=True)
            return False

    def load_state(self, thread_id: str) -> dict:
        """Loads the LangChain state from disk if it exists."""
        path = self._get_thread_json_path(thread_id).replace("details.json", "state.json")
        try:
            from langchain_core.messages import messages_from_dict
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "messages" in data:
                    data["messages"] = messages_from_dict(data["messages"])
                return data
        except Exception:
            logger.error(f"Failed to load state.json for thread {thread_id}", exc_info=True)
            try:
                self.log_error(thread_id, f"load_state failed: {traceback.format_exc()}", mark_failed=False)
            except Exception:
                logger.error(f"Could not record load_state failure in details.json for thread {thread_id}", exc_info=True)
        return None
