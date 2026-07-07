import pytest
import time
import json
import os
import uuid
from langchain_core.messages import HumanMessage, AIMessage
from fastapi.testclient import TestClient
from core.api.main import app, orchestrator
from core.memory_manager import MemoryManager


def _wait_for_disk_status(client, thread_id, expected, timeout=5.0):
    deadline = time.time() + timeout
    details = {}
    while time.time() < deadline:
        res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
        if res.status_code == 200:
            details = res.json()
            if details.get("status") == expected:
                return details
        time.sleep(0.1)
    return details


def test_resume_from_disk_after_restart(client, mock_llm_provider, clean_memory):
    """Bulgu 7/8: RAM'de olmayan (restart edilmiş) bir thread diskteki state.json'dan devam edebilmeli."""
    thread_id = str(uuid.uuid4())
    mm = MemoryManager("test", thread_id)
    mm.init_thread_json(thread_id, "Orijinal görev")
    mm.update_thread_status(thread_id, "ended")
    assert mm.save_state(thread_id, {
        "messages": [HumanMessage(content="Orijinal görev"), AIMessage(content="İlk cevap")],
        "thread_id": thread_id,
        "agent_id": "test",
    })
    assert thread_id not in orchestrator.active_threads

    res = client.post(f"/api/v1/agent/test/threads/{thread_id}/triggerUpdate", json={"message": "Devam et"})
    assert res.status_code == 200
    assert res.json()["status"] == "resumed"

    details = _wait_for_disk_status(client, thread_id, "ended")
    assert details.get("status") == "ended"

    with open(os.path.join("agents", "test", "memory", thread_id, "state.json"), encoding="utf-8") as f:
        state_data = json.load(f)
    contents = [m.get("data", {}).get("content", "") for m in state_data["messages"]]
    assert any("Orijinal görev" in c for c in contents)
    assert any("[SYSTEM RESUME]" in c for c in contents)


def test_inject_queues_message_in_starting_and_resuming_windows():
    """Bulgu 12: starting/resuming penceresinde gelen triggerUpdate 500 yerine kuyruklanmalı."""
    thread_id = f"unit-{uuid.uuid4()}"
    orchestrator.active_threads[thread_id] = {
        "agent_id": "test", "status": "starting", "os_thread": None, "runtime_interrupt": None
    }
    try:
        assert orchestrator.inject_runtime_message(thread_id, "erken mesaj") == "injected"
        assert orchestrator.active_threads[thread_id]["runtime_interrupt"] == "erken mesaj"

        orchestrator.active_threads[thread_id]["status"] = "resuming"
        assert orchestrator.inject_runtime_message(thread_id, "ikinci mesaj") == "injected"
        assert orchestrator.active_threads[thread_id]["runtime_interrupt"] == "erken mesaj\nikinci mesaj"
    finally:
        del orchestrator.active_threads[thread_id]


def test_resume_on_active_thread_queues_instead_of_double_execution():
    """Bulgu 12: aktif bir thread'e resume çağrısı ikinci bir OS thread başlatmamalı."""
    thread_id = f"unit-{uuid.uuid4()}"
    orchestrator.active_threads[thread_id] = {
        "agent_id": "test", "status": "resuming", "os_thread": None, "runtime_interrupt": None
    }
    try:
        assert orchestrator.resume_agent_async(thread_id, "yarışan mesaj", None, [], agent_id="test") is True
        assert orchestrator.active_threads[thread_id]["runtime_interrupt"] == "yarışan mesaj"
        assert orchestrator.active_threads[thread_id]["status"] == "resuming"
    finally:
        del orchestrator.active_threads[thread_id]


def test_trigger_update_unknown_thread_returns_404(client):
    """Bulgu 19: bilinmeyen thread'e triggerUpdate 404 dönmeli ve boş klasör oluşturmamalı."""
    ghost = str(uuid.uuid4())
    res = client.post(f"/api/v1/agent/test/threads/{ghost}/triggerUpdate", json={"message": "merhaba"})
    assert res.status_code == 404
    assert not os.path.exists(os.path.join("agents", "test", "memory", ghost))


@pytest.mark.parametrize("disk_status,expected", [
    ("starting", "interrupted_by_server_restart"),
    ("running", "interrupted_by_server_restart"),
    ("resuming", "interrupted_by_server_restart"),
    ("ended", "ended"),
    ("failed", "failed"),
    ("step_limit_reached", "step_limit_reached"),
])
def test_list_and_detail_status_consistency(client, clean_memory, disk_status, expected):
    """Bulgu 9: list ve detail endpointleri aynı thread için AYNI statüyü dönmeli."""
    thread_id = str(uuid.uuid4())
    mm = MemoryManager("test", thread_id)
    mm.init_thread_json(thread_id, "status testi")
    mm.update_thread_status(thread_id, disk_status)
    assert thread_id not in orchestrator.active_threads

    detail_status = client.get(f"/api/v1/agent/test/threads/{thread_id}").json()["status"]
    list_status = client.get("/api/v1/agent/test/threads").json()["threads"][thread_id]["status"]
    assert detail_status == expected
    assert list_status == expected


def test_corrupted_details_reported_not_hidden(client, clean_memory):
    """Bulgu 4: bozuk details.json listeden sessizce düşürülmemeli, 'corrupted' raporlanmalı."""
    thread_id = str(uuid.uuid4())
    thread_dir = os.path.join("agents", "test", "memory", thread_id)
    os.makedirs(thread_dir, exist_ok=True)
    with open(os.path.join(thread_dir, "details.json"), "w", encoding="utf-8") as f:
        f.write('{"thread_id": "yarim kalan json')

    detail = client.get(f"/api/v1/agent/test/threads/{thread_id}").json()
    assert detail["status"] == "corrupted"

    listing = client.get("/api/v1/agent/test/threads").json()["threads"]
    assert listing[thread_id]["status"] == "corrupted"


def test_lifespan_scheduler_smoke():
    """Scheduler'ın lifespan ile hatasız start/stop olduğunu doğrular."""
    with TestClient(app) as lifespan_client:
        res = lifespan_client.get("/api/v1/agent/test/threads")
        assert res.status_code == 200
