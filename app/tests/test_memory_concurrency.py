import json
import os
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from core.memory_manager import MemoryManager


def test_details_json_survives_concurrent_writers_and_readers():
    """Bulgu 4: eşzamanlı yazma/okuma altında details.json her an geçerli JSON kalmalı."""
    agent_id = "test_concurrency"
    thread_id = str(uuid.uuid4())
    try:
        mm = MemoryManager(agent_id, thread_id)
        mm.init_thread_json(thread_id, "stres testi")
        path = os.path.join("agents", agent_id, "memory", thread_id, "details.json")

        def writer(i):
            mm.log_llm_call(thread_id, f"prompt-{i}", f"response-{i}", 1)
            mm.update_thread_status(thread_id, "running" if i % 2 else "ended")
            mm.log_tool_call(thread_id, f"tool-{i}", {"i": i}, "ok")

        def reader(_):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            assert "llm_calls" in data

        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = []
            for i in range(100):
                futures.append(pool.submit(writer, i))
                futures.append(pool.submit(reader, i))
            for f in futures:
                f.result()

        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert len(data["llm_calls"]) == 100
        assert len(data["tool_calls"]) == 100
        assert data["total_tokens"] == 100
    finally:
        shutil.rmtree(os.path.join("agents", agent_id), ignore_errors=True)
