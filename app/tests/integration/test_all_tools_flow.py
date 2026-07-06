import pytest
import time
import json
from langchain_core.messages import AIMessage
from core.api.main import orchestrator

def test_mega_scenario_all_tools_flow(client, monkeypatch, clean_memory):
    """
    Senaryo: Ajanın sırasıyla tüm oluşturduğumuz araçları çağırdığı mega test.
    FakeLLM içine tüm toolları sırasıyla kullanan sahte cevaplar (tool_calls) enjekte edilir.
    Böylece hiçbir tool testsiz geçmemiş olur.
    """
    from core.llms.openai_provider import OpenAIProvider
    from tests.conftest import FakeLangchainLLM
    import sys
    from unittest.mock import MagicMock
    
    mock_jira = MagicMock()
    mock_jira.JIRA.return_value.issue.return_value.key = "PROJ-1"
    mock_jira.JIRA.return_value.issue.return_value.fields.summary = "Mock Summary"
    mock_jira.JIRA.return_value.issue.return_value.fields.description = "Mock Desc"
    mock_jira.JIRA.return_value.issue.return_value.fields.status.name = "Mock Status"
    sys.modules['jira'] = mock_jira
    
    # 1. Aşama: İzole Dosyaya yazı yaz
    msg_volume = AIMessage(content="", tool_calls=[{
        "id": "call_vol", "name": "local_isolated_volume_tool",
        "args": {"action": "write", "file_name": "test.txt", "content": "print('hello from sandbox')"}
    }])
    
    # 2. Aşama: Python kodunu Sandbox ile çalıştır
    msg_sandbox = AIMessage(content="", tool_calls=[{
        "id": "call_sand", "name": "subprocess_python_sandbox_tool",
        "args": {"script_content": "import sys\nprint('Merhaba!')"}
    }])
    
    # 3. Aşama: İnternetten veri çek
    msg_web = AIMessage(content="", tool_calls=[{
        "id": "call_web", "name": "duckduckgo_web_search_tool",
        "args": {"action": "search", "query": "LangGraph"}
    }])
    
    # 4. Aşama: REST API Çağır
    msg_rest = AIMessage(content="", tool_calls=[{
        "id": "call_rest", "name": "requests_rest_api_tool",
        "args": {"method": "GET", "url": "https://jsonplaceholder.typicode.com/todos/1"}
    }])
    
    # 5. Aşama: SQL Tool (Sadece SELECT)
    msg_sql = AIMessage(content="", tool_calls=[{
        "id": "call_sql", "name": "sqlalchemy_database_tool",
        "args": {"query": "SELECT 1"}
    }])
    
    # 6. Aşama: Docker Tool
    msg_docker = AIMessage(content="", tool_calls=[{
        "id": "call_docker", "name": "docker_socket_manager_tool",
        "args": {"action": "list"}
    }])
    
    # 7. Aşama: RAG Tool
    msg_rag = AIMessage(content="", tool_calls=[{
        "id": "call_rag", "name": "mock_rag_search_tool",
        "args": {"query": "test rule"}
    }])
    
    # 8. Aşama: OpenProject Tool
    msg_op = AIMessage(content="", tool_calls=[{
        "id": "call_op", "name": "open_project_tool",
        "args": {"action": "get_task", "task_id": 1}
    }])
    
    # 9. Aşama: Jira Tool
    msg_jira = AIMessage(content="", tool_calls=[{
        "id": "call_jira", "name": "jira_tool",
        "args": {"action": "get_issue", "issue_key": "PROJ-1"}
    }])
    
    # 10. Aşama: Git Tool
    msg_git = AIMessage(content="", tool_calls=[{
        "id": "call_git", "name": "git_tool",
        "args": {"command": "status"}
    }])
    
    # Final Mesajı
    final_msg = AIMessage(content="Mega Görev Başarıyla Tamamlandı.")
    
    def fake_init(self, config):
        self.config = config
        self.model_name = "mock-model"
        self.endpoint = "mock-endpoint"
        self._llm = FakeLangchainLLM(responses=[
            msg_volume, msg_sandbox, msg_web, msg_rest, 
            msg_sql, msg_docker, msg_rag, msg_op, msg_jira, msg_git, final_msg
        ])
        
    monkeypatch.setattr(OpenAIProvider, "__init__", fake_init)
    
    # Mega-Test Tetikleme
    response = client.post("/api/v1/agent/test/trigger", json={"text": "Tüm toolları test et"})
    assert response.status_code == 202
    thread_id = response.json()["thread_id"]
    
    # Asenkron işlemin bitmesini bekle
    for _ in range(50):
        if orchestrator.active_threads[thread_id]["status"] == "ended":
            break
        time.sleep(0.1)
        
    assert orchestrator.active_threads[thread_id]["status"] == "ended"
    
    # Detay JSON kontrolü - 8 adet Tool Call yapılmış olması gerekiyor
    details_res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
    assert details_res.status_code == 200
    details = details_res.json()
    
    assert details["status"] == "ended"
    assert len(details["tool_calls"]) == 10
    
    # Tool sonuçlarını kabaca doğrulayalım (Hata mesajı dönebilir, önemli olan çağrılmış olması)
    tool_names_called = [tc["tool"] for tc in details["tool_calls"]]
    assert "local_isolated_volume_tool" in tool_names_called
    assert "subprocess_python_sandbox_tool" in tool_names_called
    assert "duckduckgo_web_search_tool" in tool_names_called
    assert "requests_rest_api_tool" in tool_names_called
    assert "sqlalchemy_database_tool" in tool_names_called
    assert "docker_socket_manager_tool" in tool_names_called
    assert "mock_rag_search_tool" in tool_names_called
    assert "open_project_tool" in tool_names_called
    assert "jira_tool" in tool_names_called
    assert "git_tool" in tool_names_called
