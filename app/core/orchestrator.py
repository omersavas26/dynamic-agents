import os
import shutil
import threading
import uuid
import traceback
import logging
from typing import Dict, Any

from langgraph.errors import GraphRecursionError

from .memory_manager import MemoryManager
from .graph import AgentGraph
from .state import AgentState
from langchain_core.messages import HumanMessage

logger = logging.getLogger("Orchestrator")
logger.setLevel(logging.DEBUG)

# Statuses that mean an OS thread is (or is about to be) executing the graph
ACTIVE_STATUSES = ("starting", "running", "resuming")
# Statuses that mean execution finished and the thread can be resumed
RESUMABLE_STATUSES = ("ended", "failed", "step_limit_reached", "resumed_from_disk")


class Orchestrator:
    """Manages OS-level threads and execution of agent graphs."""

    def __init__(self):
        # Keeps track of running graphs and states
        self.active_threads: Dict[str, dict] = {}
        # Serializes inject/resume/status transitions to avoid double execution
        self._lock = threading.Lock()

    def execute_agent_async(self, agent_id: str, trigger_payload: Any, llm_provider, tools, max_steps: int = 25):
        """Starts a new OS thread to execute the agent."""
        thread_id = str(uuid.uuid4())

        # Init tracking synchronously BEFORE returning
        memory_manager = MemoryManager(agent_id, thread_id)
        memory_manager.init_thread_json(thread_id, trigger_payload)

        # Start the background thread
        os_thread = threading.Thread(
            target=self._run_graph_wrapper,
            args=(thread_id, agent_id, trigger_payload, llm_provider, tools, max_steps),
            daemon=True
        )

        with self._lock:
            self.active_threads[thread_id] = {
                "agent_id": agent_id,
                "status": "starting",
                "os_thread": os_thread,
                "runtime_interrupt": None
            }

        os_thread.start()
        logger.info(f"Agent [{agent_id}] Thread [{thread_id}] spawned for execution.")
        return thread_id

    def _queue_interrupt(self, entry: dict, message: str):
        existing = entry.get("runtime_interrupt")
        entry["runtime_interrupt"] = f"{existing}\n{message}" if existing else message

    def inject_runtime_message(self, thread_id: str, message: str) -> str:
        """Injects a message into an active thread, or reports it as resumable."""
        with self._lock:
            entry = self.active_threads.get(thread_id)
            if not entry:
                return "not_found"

            status = entry.get("status")
            if status in ACTIVE_STATUSES:
                # Also covers the starting/resuming windows: the message is queued
                # and consumed by the next agent node, so it is never lost.
                self._queue_interrupt(entry, message)
                logger.info(f"Thread [{thread_id}] injected with new runtime message (status={status}).")
                return "injected"
            if status in RESUMABLE_STATUSES:
                logger.info(f"Thread [{thread_id}] is {status}. Will resume.")
                return "ended"
        return "not_found"

    def resume_agent_async(self, thread_id: str, message: str, llm_provider, tools, max_steps: int = 25, agent_id: str = None):
        """Resumes an ended thread by spawning a new OS thread."""
        old_state = None
        with self._lock:
            entry = self.active_threads.get(thread_id)
            if entry:
                # Guard against races: if another caller already resumed (or the
                # thread is still executing), queue the message instead of
                # spawning a second OS thread on the same state files.
                if entry.get("status") in ACTIVE_STATUSES:
                    self._queue_interrupt(entry, message)
                    logger.info(f"Thread [{thread_id}] already active; message queued instead of double-resume.")
                    return True
                old_state = entry.get("state")
                if not agent_id:
                    agent_id = entry["agent_id"]

        if not old_state and agent_id:
            memory_manager = MemoryManager(agent_id, thread_id)
            old_state = memory_manager.load_state(thread_id)

        if not old_state:
            return False

        os_thread = threading.Thread(
            target=self._resume_graph_wrapper,
            args=(thread_id, agent_id, message, llm_provider, tools, max_steps, old_state),
            daemon=True
        )

        with self._lock:
            entry = self.active_threads.get(thread_id)
            if entry and entry.get("status") in ACTIVE_STATUSES:
                self._queue_interrupt(entry, message)
                logger.info(f"Thread [{thread_id}] became active during resume; message queued.")
                return True
            self.active_threads[thread_id] = {
                "agent_id": agent_id,
                "status": "resuming",
                "os_thread": os_thread,
                "runtime_interrupt": None,
                "state": old_state
            }

        os_thread.start()
        logger.info(f"Agent [{agent_id}] Thread [{thread_id}] resumed for execution.")
        return True

    def _finalize_success(self, thread_id: str, memory_manager: MemoryManager, state: dict):
        saved = memory_manager.save_state(thread_id, state)
        memory_manager.update_thread_status(thread_id, "ended")
        entry = self.active_threads[thread_id]
        entry["status"] = "ended"
        # Free RAM: the state lives on disk now; keep it only if persisting failed
        entry["state"] = None if saved else state
        entry["os_thread"] = None

    def _finalize_failure(self, thread_id: str, memory_manager: MemoryManager, state: dict, status: str, error_trace: str):
        logger.error(f"CRITICAL ERROR in Thread {thread_id}:\n{error_trace}")
        memory_manager.log_error(thread_id, error_trace, mark_failed=(status == "failed"))
        if status != "failed":
            memory_manager.update_thread_status(thread_id, status)
        entry = self.active_threads[thread_id]
        entry["status"] = status
        entry["os_thread"] = None
        # Persist the last known state so the thread can be resumed after failure/restart
        if state and state.get("messages"):
            saved = memory_manager.save_state(thread_id, state)
            entry["state"] = None if saved else state

    def _stream_graph(self, app, state: dict, thread_id: str, memory_manager: MemoryManager, max_steps: int):
        for output in app.stream(state, config={"recursion_limit": max_steps}):
            # Capture the state updates to persist them
            for node_name, node_output in output.items():
                if "messages" in node_output:
                    state["messages"].extend(node_output["messages"])
            # Persist after every super-step so a crash/restart can resume from here
            memory_manager.save_state(thread_id, state)

    def _cleanup_workspace_repo(self, agent_id: str, thread_id: str):
        repo_path = os.path.abspath(os.path.join("agents", agent_id, "memory", thread_id, "workspace", "repo"))
        if os.path.exists(repo_path):
            try:
                shutil.rmtree(repo_path)
                logger.info(f"Cleaned up isolated repo directory at {repo_path}")
            except Exception as cleanup_err:
                logger.warning(f"Failed to cleanup repo directory: {cleanup_err}")

    def _run_graph_wrapper(self, thread_id: str, agent_id: str, trigger_payload: Any, llm_provider, tools, max_steps: int):
        """The actual function that runs inside the OS thread with Global Exception Catching."""
        memory_manager = MemoryManager(agent_id, thread_id)
        state = None

        try:
            # Update status to running
            memory_manager.update_thread_status(thread_id, "running")
            self.active_threads[thread_id]["status"] = "running"

            # Setup State
            initial_message = str(trigger_payload)
            memory_manager.append_to_full_memory(f"TRIGGER RECEIVED: {initial_message}")

            state = {
                "messages": [HumanMessage(content=initial_message)],
                "thread_id": thread_id,
                "agent_id": agent_id
            }

            # Build and run graph
            agent_graph = AgentGraph(agent_id, llm_provider, tools, memory_manager, self.active_threads)

            self._stream_graph(agent_graph.graph, state, thread_id, memory_manager, max_steps)

            self._finalize_success(thread_id, memory_manager, state)
            logger.info(f"Agent [{agent_id}] Thread [{thread_id}] execution completed normally.")

        except GraphRecursionError:
            self._finalize_failure(thread_id, memory_manager, state, "step_limit_reached", traceback.format_exc())
        except Exception:
            # GLOBAL EXCEPTION CATCHING
            self._finalize_failure(thread_id, memory_manager, state, "failed", traceback.format_exc())
        finally:
            self._cleanup_workspace_repo(agent_id, thread_id)

    def _resume_graph_wrapper(self, thread_id: str, agent_id: str, message: str, llm_provider, tools, max_steps: int, state: dict):
        """Resumes the graph execution from the previous state."""
        memory_manager = MemoryManager(agent_id, thread_id)

        try:
            memory_manager.update_thread_status(thread_id, "running", reason="Resumed with new message")
            self.active_threads[thread_id]["status"] = "running"

            # Inject new message into state
            state["messages"].append(HumanMessage(content=f"[SYSTEM RESUME]: {message}"))
            memory_manager.append_to_full_memory(f"THREAD RESUMED WITH MESSAGE: {message}")

            agent_graph = AgentGraph(agent_id, llm_provider, tools, memory_manager, self.active_threads)

            self._stream_graph(agent_graph.graph, state, thread_id, memory_manager, max_steps)

            self._finalize_success(thread_id, memory_manager, state)
            logger.info(f"Agent [{agent_id}] Thread [{thread_id}] resume execution completed normally.")

        except GraphRecursionError:
            self._finalize_failure(thread_id, memory_manager, state, "step_limit_reached", traceback.format_exc())
        except Exception:
            self._finalize_failure(thread_id, memory_manager, state, "failed", traceback.format_exc())
        finally:
            self._cleanup_workspace_repo(agent_id, thread_id)
