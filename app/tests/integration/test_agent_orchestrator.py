import pytest
import time
import json
from langchain_core.messages import AIMessage
from core.api.main import orchestrator

def test_agent_tool_execution_flow(client, monkeypatch, clean_memory):
    """
    Senaryo B: Ajanın bir tool çağırması ve başarıyla tamamlaması senaryosu.
    FakeLLM içine tool_calls barındıran sahte bir cevap enjekte ediyoruz.
    """
    from core.llms.openai_provider import OpenAIProvider
    from tests.conftest import FakeLangchainLLM
    
    # 1. Aşama: Tool Çağrısı (Model tool istiyor)
    tool_request_msg = AIMessage(
        content="",
        tool_calls=[{
            "id": "mock_call_001",
            "name": "open_project_tool",
            "args": {"query": "Yeni task oluştur", "task_id": "1"}
        }]
    )
    
    # 2. Aşama: Tool cevabından sonra LLM son kararı veriyor
    final_msg = AIMessage(content="Görev OpenProject üzerinde başarıyla oluşturuldu.")
    
    def fake_init(self, config):
        self.config = config
        self.model_name = "mock-model"
        self.endpoint = "mock-endpoint"
        # Sırayla cevapları dönmesi için listeyi veriyoruz
        self._llm = FakeLangchainLLM(responses=[tool_request_msg, final_msg])
        
    monkeypatch.setattr(OpenAIProvider, "__init__", fake_init)
    
    # Tetikleme
    response = client.post("/api/v1/agent/test/trigger", json={"text": "Task yarat"})
    assert response.status_code == 202
    thread_id = response.json()["thread_id"]
    
    # OS Thread asenkron çalışıyor, bitmesini bekle
    # Polling yapıyoruz (maks 3 saniye)
    for _ in range(30):
        if orchestrator.active_threads[thread_id]["status"] == "ended":
            break
        time.sleep(0.1)
        
    assert orchestrator.active_threads[thread_id]["status"] == "ended"
    
    # Detay JSON kontrolü
    details_res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
    assert details_res.status_code == 200
    details = details_res.json()
    
    assert details["status"] == "ended"
    # LLM iki kere çağrıldı (biri ilk giriş, diğeri tool cevabı sonrası)
    assert len(details["llm_calls"]) == 2
    # Tool 1 kere çağrıldı
    assert len(details["tool_calls"]) == 1
    assert details["tool_calls"][0]["tool"] == "open_project_tool"
    assert "Simulated OpenProject action" in details["tool_calls"][0]["result"] or "Error:" in details["tool_calls"][0]["result"]

def test_agent_global_exception_handling(client, monkeypatch, clean_memory):
    """
    Senaryo C: Eğer LLM veya Graph içinde kritik bir hata (Exception) çıkarsa
    Orchestrator'ün çökmemesi ve status'ün failed'a dönmesi lazım.
    """
    from core.llms.openai_provider import OpenAIProvider
    
    def fake_init(self, config):
        class CrashingLLM:
            def invoke(self, messages):
                raise TimeoutError("LLM Bağlantısı Koptu (Mock Error)")
            def bind_tools(self, tools):
                return self
        
        self.config = config
        self.model_name = "mock"
        self.endpoint = "mock"
        self._llm = CrashingLLM()
        
    monkeypatch.setattr(OpenAIProvider, "__init__", fake_init)
    
    response = client.post("/api/v1/agent/test/trigger", json={"text": "Fail test"})
    assert response.status_code == 202
    thread_id = response.json()["thread_id"]
    
    # Hatanın fırlayıp state'in failed olmasını bekle
    for _ in range(30):
        if orchestrator.active_threads[thread_id]["status"] == "failed":
            break
        time.sleep(0.1)
        
    assert orchestrator.active_threads[thread_id]["status"] == "failed"
    
    # Errors listesinin dolu olduğunu onayla
    details_res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
    details = details_res.json()
    
    assert len(details["errors"]) == 1
    assert "TimeoutError" in details["errors"][0]["error"]
    assert "LLM Bağlantısı Koptu" in details["errors"][0]["error"]
