import pytest
import time
import json
import sys
from unittest.mock import MagicMock
from langchain_core.messages import AIMessage
from core.api.main import orchestrator


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload)

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass


def _fake_requests_get(url, **kwargs):
    if "jsonplaceholder" in url:
        return FakeResponse({"userId": 1, "id": 1, "title": "delectus aut autem", "completed": False})
    if url.endswith("/activities"):
        return FakeResponse({"_embedded": {"elements": []}})
    if "/work_packages/" in url:
        return FakeResponse({
            "subject": "Mock OP Subject",
            "description": {"raw": "Mock OP Description"},
            "_links": {"status": {"title": "In progress"}}
        })
    return FakeResponse({}, status_code=404)


class FakeDDGS:
    def text(self, query, max_results=5):
        return [{
            "title": "LangGraph Docs",
            "href": "https://langchain-ai.github.io/langgraph/",
            "body": "LangGraph is a framework for building agents."
        }]


def test_mega_scenario_all_tools_flow(client, monkeypatch, clean_memory):
    """
    Senaryo: Ajanın sırasıyla tüm oluşturduğumuz araçları çağırdığı mega test.
    FakeLLM içine tüm toolları sırasıyla kullanan sahte cevaplar (tool_calls) enjekte edilir.
    Tüm dış I/O (web, REST, OpenProject, Jira, Docker, git) mock'lanır; test %100 offline
    çalışır ve her tool'un SONUÇ İÇERİĞİ doğrulanır.
    """
    from core.llms.openai_provider import OpenAIProvider
    from tests.conftest import FakeLangchainLLM

    # --- Dış dünya mock'ları (monkeypatch ile; test sonrası otomatik geri alınır) ---
    mock_jira = MagicMock()
    mock_jira.JIRA.return_value.issue.return_value.key = "PROJ-1"
    mock_jira.JIRA.return_value.issue.return_value.fields.summary = "Mock Summary"
    mock_jira.JIRA.return_value.issue.return_value.fields.description = "Mock Desc"
    mock_jira.JIRA.return_value.issue.return_value.fields.status.name = "Mock Status"
    monkeypatch.setitem(sys.modules, "jira", mock_jira)

    monkeypatch.setattr("core.tools.rest_tool.requests.get", _fake_requests_get)
    monkeypatch.setattr("core.tools.web_tool.DDGS", FakeDDGS)

    fake_container = MagicMock()
    fake_container.short_id = "abc123"
    fake_container.name = "fake_container"
    fake_container.status = "running"
    fake_docker_client = MagicMock()
    fake_docker_client.containers.list.return_value = [fake_container]
    monkeypatch.setattr("core.tools.docker_tool.docker.DockerClient", MagicMock(return_value=fake_docker_client))

    fake_git_result = MagicMock()
    fake_git_result.stdout = "On branch main\nnothing to commit, working tree clean"
    fake_git_result.stderr = ""
    fake_git_result.returncode = 0
    monkeypatch.setattr("core.tools.git_tool.subprocess.run", MagicMock(return_value=fake_git_result))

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
        "args": {"query": "SELECT 1 AS value"}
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
    for _ in range(100):
        if orchestrator.active_threads[thread_id]["status"] == "ended":
            break
        time.sleep(0.1)

    assert orchestrator.active_threads[thread_id]["status"] == "ended"

    # Detay JSON kontrolü - 10 adet Tool Call yapılmış olması gerekiyor
    details_res = client.get(f"/api/v1/agent/test/threads/{thread_id}")
    assert details_res.status_code == 200
    details = details_res.json()

    assert details["status"] == "ended"
    assert len(details["tool_calls"]) == 10

    # Her tool için SONUÇ İÇERİĞİ doğrulanır (yalnızca "çağrıldı mı" değil)
    results = {tc["tool"]: str(tc["result"]) for tc in details["tool_calls"]}

    assert "Successfully wrote to test.txt" in results["local_isolated_volume_tool"]
    assert "Merhaba!" in results["subprocess_python_sandbox_tool"]
    assert "LangGraph Docs" in results["duckduckgo_web_search_tool"]
    assert "delectus aut autem" in results["requests_rest_api_tool"]
    assert "'value': 1" in results["sqlalchemy_database_tool"]
    assert "fake_container" in results["docker_socket_manager_tool"]
    assert "MOCK RAG RESPONSE" in results["mock_rag_search_tool"]
    assert "Mock OP Subject" in results["open_project_tool"]
    assert "Mock Summary" in results["jira_tool"]
    assert "On branch main" in results["git_tool"]
