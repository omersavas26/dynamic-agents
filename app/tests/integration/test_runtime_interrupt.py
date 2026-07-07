import time
import json
import os
from langchain_core.messages import AIMessage
from core.api.main import orchestrator


class InterruptingLLM:
    """İlk invoke, yavaş bir LLM çağrısı sırasında runtime interrupt gelmesini simüle eder."""

    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            for tid, entry in orchestrator.active_threads.items():
                if entry.get("status") == "running":
                    entry["runtime_interrupt"] = "Plan değişti, raporu Türkçe hazırla."
            return AIMessage(content="İlk cevap (interrupt işlenmeden önce üretildi).")
        return AIMessage(content="Interrupt mesajı işlendi.")

    def bind_tools(self, tools):
        return self


def test_interrupt_during_llm_call_does_not_crash_thread(client, monkeypatch, clean_memory):
    """
    Bulgu 1: LLM invoke çalışırken set edilen interrupt, path map'te olmayan
    "agent" hedefi yüzünden thread'i çökertiyordu. Artık graph agent node'una
    geri dönmeli, interrupt işlenmeli ve thread "ended" olmalı.
    Bulgu 6: [SYSTEM INTERRUPT] mesajı persist edilen state.json'da yer almalı.
    """
    from core.llms.openai_provider import OpenAIProvider

    def fake_init(self, config):
        self.config = config
        self.model_name = "mock-model"
        self.endpoint = "mock-endpoint"
        self._llm = InterruptingLLM()

    monkeypatch.setattr(OpenAIProvider, "__init__", fake_init)

    response = client.post("/api/v1/agent/test/trigger", json={"text": "Uzun görev"})
    assert response.status_code == 202
    thread_id = response.json()["thread_id"]

    for _ in range(50):
        if orchestrator.active_threads[thread_id]["status"] in ("ended", "failed"):
            break
        time.sleep(0.1)

    assert orchestrator.active_threads[thread_id]["status"] == "ended"

    details_res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
    assert details_res.status_code == 200
    details = details_res.json()
    assert details["status"] == "ended"
    assert len(details["llm_calls"]) == 2

    state_path = os.path.join("agents", "test", "memory", thread_id, "state.json")
    assert os.path.exists(state_path)
    with open(state_path, "r", encoding="utf-8") as f:
        state_data = json.load(f)
    contents = [m.get("data", {}).get("content", "") for m in state_data["messages"]]
    assert any("[SYSTEM INTERRUPT]" in c for c in contents)
    assert any("Interrupt mesajı işlendi." in c for c in contents)
