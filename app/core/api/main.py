from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import json
import logging
import os
import shutil
from pydantic import BaseModel

from ..memory_manager import MemoryManager
from ..orchestrator import Orchestrator, ACTIVE_STATUSES
from ..llms.openai_provider import OpenAIProvider
from ..tools.openproject_tool import OpenProjectToolFactory
from ..tools.volume_tool import LocalIsolatedVolumeToolFactory
from ..tools.sandbox_tool import SubprocessPythonSandboxToolFactory
from ..tools.web_tool import DuckDuckGoWebSearchToolFactory
from ..tools.rest_tool import RequestsRestAPIToolFactory
from ..tools.sql_tool import SQLAlchemyDatabaseToolFactory
from ..tools.docker_tool import DockerSocketManagerToolFactory
from ..tools.rag_tool import MockRAGSearchToolFactory
from ..tools.jira_tool import JiraToolFactory
from ..tools.git_tool import GitToolFactory
from ..config_parser import apply_env_overrides

from contextlib import asynccontextmanager
from ..scheduler import AgentScheduler

logger = logging.getLogger("AgentAPI")
logger.setLevel(logging.INFO)

# Scheduler must be defined before lifespan, but it needs trigger_agent_internal
# So we'll define a placeholder and attach it
agent_scheduler = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    if agent_scheduler:
        agent_scheduler.start()
    yield
    if agent_scheduler:
        agent_scheduler.stop()

app = FastAPI(title="Enterprise LangGraph Agent API", lifespan=lifespan)
orchestrator = Orchestrator()

def load_agent_config(agent_id: str):
    path = os.path.join("agents", agent_id, "config.json")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Agent config not found")
    with open(path, "r", encoding="utf-8") as f:
        config = json.load(f)
        
    # Apply .NET Core style environment overrides (e.g. llm__model_name=gpt-4)
    apply_env_overrides(config)
    return config

def initialize_agent_components(config: dict):
    # Init LLM
    llm_config = config.get("llm", {})
    if llm_config.get("provider") == "OpenAIProvider":
        llm = OpenAIProvider(llm_config)
    else:
        raise ValueError(f"Unsupported LLM provider: {llm_config.get('provider')}")
        
    # Init Tools
    tools = []
    factory_map = {
        "OpenProjectTool": OpenProjectToolFactory,
        "LocalIsolatedVolumeTool": LocalIsolatedVolumeToolFactory,
        "SubprocessPythonSandboxTool": SubprocessPythonSandboxToolFactory,
        "DuckDuckGoWebSearchTool": DuckDuckGoWebSearchToolFactory,
        "RequestsRestAPITool": RequestsRestAPIToolFactory,
        "SQLAlchemyDatabaseTool": SQLAlchemyDatabaseToolFactory,
        "DockerSocketManagerTool": DockerSocketManagerToolFactory,
        "MockRAGSearchTool": MockRAGSearchToolFactory,
        "JiraTool": JiraToolFactory,
        "GitTool": GitToolFactory
    }
    
    for tool_cfg in config.get("tools", []):
        if tool_cfg.get("enabled"):
            tool_name = tool_cfg.get("name")
            factory_class = factory_map.get(tool_name)
            if factory_class:
                factory = factory_class(tool_cfg.get("config", {}))
                tools.append(factory.create_tool())
            else:
                logger.warning(f"Unknown tool '{tool_name}' in config; it will be skipped. Available: {sorted(factory_map)}")

    return llm, tools

def trigger_agent_internal(agent_id: str, config: dict, payload: any) -> str:
    llm, tools = initialize_agent_components(config)
    max_steps = config.get("max_steps", 25)
    return orchestrator.execute_agent_async(agent_id, payload, llm, tools, max_steps)

# Initialize the global scheduler now that trigger_agent_internal is defined
def inject_message_callback(agent_id: str, thread_id: str, payload: str):
    status = orchestrator.inject_runtime_message(thread_id, payload)
    if status == "ended" or status == "not_found":
        config = load_agent_config(agent_id)
        llm, tools = initialize_agent_components(config)
        max_steps = config.get("max_steps", 25)
        
        # Attempt to resume, which now checks disk
        success = orchestrator.resume_agent_async(thread_id, payload, llm, tools, max_steps, agent_id=agent_id)
        if success:
            return thread_id
            
        # Only spawn new thread if absolutely no state is found
        new_thread_id = trigger_agent_internal(agent_id, config, payload)

        # Copy memory from old thread to new thread to preserve context
        old_dir = os.path.join("agents", agent_id, "memory", thread_id)
        new_dir = os.path.join("agents", agent_id, "memory", new_thread_id)
        os.makedirs(new_dir, exist_ok=True)
        copied = []
        for file in ["memory.md", "plan.md", "summary_memory.md"]:
            old_file = os.path.join(old_dir, file)
            new_file = os.path.join(new_dir, file)
            if os.path.exists(old_file):
                shutil.copy2(old_file, new_file)
                copied.append(file)
        if copied:
            logger.info(f"Copied context files {copied} from thread {thread_id} to {new_thread_id}.")
        else:
            logger.warning(f"No context files found to copy from thread {thread_id}; new thread {new_thread_id} starts without prior context.")

        return new_thread_id
    return thread_id

agent_scheduler = AgentScheduler(trigger_agent_internal, inject_message_callback)

@app.post("/api/v1/agent/{agent_id}/trigger", status_code=202)
async def trigger_agent(agent_id: str, request: Request):
    """Triggers the agent and returns a thread ID immediately (Non-blocking)."""
    config = load_agent_config(agent_id)
    
    # Check if HTTP trigger is enabled
    http_trigger = next((t for t in config.get("triggers", []) if t.get("type") == "HTTPListener"), None)
    if not http_trigger or not http_trigger.get("enabled"):
        raise HTTPException(status_code=403, detail="HTTP trigger is not enabled for this agent")
        
    try:
        payload = await request.json()
    except Exception:
        payload = (await request.body()).decode()
        
    thread_id = trigger_agent_internal(agent_id, config, payload)
    
    return JSONResponse(status_code=202, content={
        "status": "accepted",
        "thread_id": thread_id,
        "message": "Agent execution started in background",
        "received_payload": payload
    })

def resolve_thread_status(agent_id: str, thread_id: str, disk_status: str) -> str:
    """Single source of truth for the effective thread status (used by list AND detail).

    ZOMBIE THREAD DETECTION: a thread marked active on disk but unknown to the
    orchestrator was killed by a server restart. The corrected status is also
    persisted so both endpoints keep returning the same value.
    """
    if disk_status in ACTIVE_STATUSES and thread_id not in orchestrator.active_threads:
        MemoryManager(agent_id).update_thread_status(
            thread_id, "interrupted_by_server_restart", reason="Zombie thread detected after server restart"
        )
        return "interrupted_by_server_restart"
    return disk_status

@app.get("/api/v1/agent/{agent_id}/threads")
async def list_threads(agent_id: str):
    """Lists all threads for an agent directly from the memory directory."""
    threads = {}
    memory_dir = os.path.join("agents", agent_id, "memory")
    if os.path.exists(memory_dir):
        for thread_id in os.listdir(memory_dir):
            thread_dir = os.path.join(memory_dir, thread_id)
            if os.path.isdir(thread_dir):
                json_path = os.path.join(thread_dir, "details.json")
                if os.path.exists(json_path):
                    try:
                        with open(json_path, "r", encoding="utf-8") as f:
                            data = json.load(f)

                        status = resolve_thread_status(agent_id, thread_id, data.get("status", "unknown"))
                        threads[thread_id] = {
                            "agent_id": agent_id,
                            "status": status,
                            "created_at": data.get("created_at")
                        }
                    except Exception:
                        logger.error(f"Could not parse details.json for thread {thread_id}", exc_info=True)
                        threads[thread_id] = {
                            "agent_id": agent_id,
                            "status": "corrupted",
                            "created_at": None
                        }

    return {"threads": threads}

@app.get("/api/v1/agent/{agent_id}/threads/{thread_id}")
async def get_thread_details(agent_id: str, thread_id: str):
    """Returns the detailed JSON for a specific thread."""
    path = os.path.join("agents", agent_id, "memory", thread_id, "details.json")
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Thread details not found on disk")

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        logger.error(f"Could not parse details.json for thread {thread_id}", exc_info=True)
        return {"thread_id": thread_id, "status": "corrupted", "error": "details.json could not be parsed"}

    data["status"] = resolve_thread_status(agent_id, thread_id, data.get("status", "unknown"))
    return data

class RuntimeUpdatePayload(BaseModel):
    message: str

@app.post("/api/v1/agent/{agent_id}/threads/{thread_id}/triggerUpdate")
async def update_running_thread(agent_id: str, thread_id: str, payload: RuntimeUpdatePayload):
    """Injects a message into a currently running thread, or resumes it if it has ended."""
    # Reject unknown threads up-front (before any directory side effects)
    details_path = os.path.join("agents", agent_id, "memory", thread_id, "details.json")
    if thread_id not in orchestrator.active_threads and not os.path.exists(details_path):
        raise HTTPException(status_code=404, detail="Thread not found for this agent.")

    status = orchestrator.inject_runtime_message(thread_id, payload.message)

    if status == "injected":
        return {"status": "success", "message": "Message injected into runtime successfully."}

    # Thread was finished or not in RAM. Resume it!
    config = load_agent_config(agent_id)
    llm, tools = initialize_agent_components(config)
    max_steps = config.get("max_steps", 25)

    success = orchestrator.resume_agent_async(thread_id, payload.message, llm, tools, max_steps, agent_id=agent_id)
    if success:
        return {"status": "resumed", "message": "Thread has been resumed with the new message."}
    raise HTTPException(
        status_code=409,
        detail="Thread exists but has no resumable state (no state.json on disk and nothing in RAM). Check the thread's errors in details.json."
    )
