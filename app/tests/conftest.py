import pytest
import os
import json
import shutil
import sys
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)
os.chdir(project_root)

from unittest.mock import MagicMock
from langchain_core.messages import AIMessage

from fastapi.testclient import TestClient
from core.api.main import app

@pytest.fixture
def client():
    return TestClient(app)

def _wipe_memory(memory_path: str):
    if os.path.exists(memory_path):
        for entry in os.listdir(memory_path):
            full_path = os.path.join(memory_path, entry)
            if os.path.isdir(full_path):
                shutil.rmtree(full_path, ignore_errors=True)
            else:
                try:
                    os.remove(full_path)
                except OSError:
                    pass

@pytest.fixture
def clean_memory():
    """Eski hafıza kalıntılarını (thread klasörleri dahil) temizler."""
    memory_path = "agents/test/memory"
    _wipe_memory(memory_path)
    yield
    _wipe_memory(memory_path)

class FakeLangchainLLM:
    """Mock for ChatOpenAI to simulate LLM responses without internet."""
    def __init__(self, responses=None):
        # Varsayılan sahte cevap
        self.responses = responses or [AIMessage(content="Görev tamamlandı! (Mocked)")]

    def invoke(self, messages):
        if self.responses:
            return self.responses.pop(0)
        return AIMessage(content="Default fake response")
        
    def bind_tools(self, tools):
        return self

@pytest.fixture
def mock_llm_provider(monkeypatch):
    """LLM bileşenini tamamen sahte (mock) objeyle değiştirir."""
    from core.llms.openai_provider import OpenAIProvider
    
    # Orjinal __init__ i ezerek api_key ihtiyacını ve ChatOpenAI kurulumunu bypass et
    def fake_init(self, config):
        self.config = config
        self.model_name = "mock-model"
        self.endpoint = "mock-endpoint"
        self._llm = FakeLangchainLLM()
        
    monkeypatch.setattr(OpenAIProvider, "__init__", fake_init)

@pytest.fixture(autouse=True)
def inject_all_tools_into_config(monkeypatch):
    """
    Testler çalışırken orijinal config.json dosyasını bozmadan, runtime'da load_agent_config
    fonksiyonunu ezerek tüm tool'ların otomatik yüklendiği bir config döneriz.
    """
    import core.api.main as main_api
    original_load = main_api.load_agent_config
    
    def fake_load_agent_config(agent_id: str):
        config = original_load(agent_id)
        # Ensure all tools exist
        all_tool_names = [
            "OpenProjectTool", "LocalIsolatedVolumeTool", "SubprocessPythonSandboxTool",
            "DuckDuckGoWebSearchTool", "RequestsRestAPITool", "SQLAlchemyDatabaseTool",
            "DockerSocketManagerTool", "MockRAGSearchTool", "JiraTool", "GitTool"
        ]
        
        if "tools" not in config:
            config["tools"] = []
            
        existing_tools = [t.get("name") for t in config.get("tools", [])]
        for t_name in all_tool_names:
            if t_name not in existing_tools:
                # Mock config for tools that need API keys
                tool_config = {}
                if t_name == "OpenProjectTool":
                    tool_config = {"api_key": "mock_api_key"}
                elif t_name == "JiraTool":
                    tool_config = {"api_token": "mock_api_token", "server_url": "mock_url"}
                elif t_name == "SQLAlchemyDatabaseTool":
                    tool_config = {"connection_string": "sqlite://"}
                    
                config["tools"].append({
                    "name": t_name,
                    "enabled": True,
                    "config": tool_config
                })
        
        # Ensure max_steps is high enough for mega-test
        config["max_steps"] = max(config.get("max_steps", 25), 50)
        
        return config
        
    monkeypatch.setattr(main_api, "load_agent_config", fake_load_agent_config)
