import pytest
import json
import os
import shutil
from unittest.mock import MagicMock, patch
from core.triggers.openproject_poller import execute_openproject_poller

@pytest.fixture
def clean_agent_state():
    """Testler oncesi ve sonrasi agent statelerini (poller file'lari) temizler."""
    os.environ["OPENPROJECT_API_KEY"] = "mock_key"
    test_agent_dir = os.path.join("agents", "test_trigger_agent")
    if os.path.exists(test_agent_dir):
        shutil.rmtree(test_agent_dir)
    yield "test_trigger_agent"
    if os.path.exists(test_agent_dir):
        shutil.rmtree(test_agent_dir)
    os.environ.pop("OPENPROJECT_API_KEY", None)

@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_detects_new_task(mock_get, clean_agent_state):
    """
    Yeni bir Work Package bulundugunda trigger_callback'in tetiklenmesini test eder.
    """
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project"}
    
    # Mock OP GET Work Packages
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "_embedded": {
            "elements": [
                {
                    "id": 100,
                    "subject": "Mock New Task",
                    "updatedAt": "2030-01-01T12:00:00Z"
                }
            ]
        }
    }
    
    # Mock OP GET Activities
    mock_act_resp = MagicMock()
    mock_act_resp.status_code = 200
    mock_act_resp.json.return_value = {}
    
    mock_get.side_effect = [mock_resp, mock_act_resp]
    
    trigger_callback = MagicMock(return_value="mock_thread_id")
    update_callback = MagicMock()
    
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, update_callback)
    
    # Callback dogrulamasi
    trigger_callback.assert_called_once()
    assert trigger_callback.call_args[0][0] == agent_id
    assert "Task ID: 100" in trigger_callback.call_args[0][2]
    update_callback.assert_not_called()
    
    # State persistence dogrulamasi
    state_file = os.path.join("agents", agent_id, "op_poller_state.json")
    mapping_file = os.path.join("agents", agent_id, "op_thread_mapping.json")
    assert os.path.exists(state_file)
    assert os.path.exists(mapping_file)
    
    with open(mapping_file, "r") as f:
        mapping = json.load(f)
        assert "100" in mapping
        assert mapping["100"]["thread_id"] == "mock_thread_id"


@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_detects_new_comment_and_updates(mock_get, clean_agent_state):
    """
    Mevcut bir goreve yapilan PM yorumunun update_callback'i tetiklemesini test eder.
    """
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project"}
    
    # Thread Mapping on hazirligi
    os.makedirs(os.path.join("agents", agent_id), exist_ok=True)
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({"100": {"thread_id": "old_thread_id", "retry_count": 0}}, f)
        
    # WP Response
    mock_wp_resp = MagicMock()
    mock_wp_resp.status_code = 200
    mock_wp_resp.json.return_value = {
        "_embedded": {
            "elements": [
                {
                    "id": 100,
                    "subject": "Mock Task",
                    "updatedAt": "2030-01-02T12:00:00Z"
                }
            ]
        }
    }
    
    # Activities Response (Yorum Iceriyor)
    mock_act_resp = MagicMock()
    mock_act_resp.status_code = 200
    mock_act_resp.json.return_value = {
        "_embedded": {
            "elements": [
                {
                    "createdAt": "2030-01-02T12:00:00Z",
                    "comment": {"raw": "This is a new user comment"},
                    "_links": {"user": {"title": "PM User"}}
                }
            ]
        }
    }
    
    mock_get.side_effect = [mock_wp_resp, mock_act_resp]
    
    trigger_callback = MagicMock()
    update_callback = MagicMock(return_value="old_thread_id")
    
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, update_callback)
    
    # trigger degil update_callback tetiklenmeli
    trigger_callback.assert_not_called()
    update_callback.assert_called_once()
    args = update_callback.call_args[0]
    assert args[0] == agent_id
    assert args[1] == "old_thread_id"
    assert "This is a new user comment" in args[2]


@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_ignores_agent_comments(mock_get, clean_agent_state):
    """
    Ajanin kendi attigi (veya signature barindiran) yorumlarin tekrar tetikleme yapmamasini saglar.
    """
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project"}
    
    # Thread Mapping on hazirligi
    os.makedirs(os.path.join("agents", agent_id), exist_ok=True)
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({"100": {"thread_id": "old_thread_id", "retry_count": 0}}, f)
        
    mock_wp_resp = MagicMock()
    mock_wp_resp.status_code = 200
    mock_wp_resp.json.return_value = {"_embedded": {"elements": [{"id": 100, "subject": "Mock", "updatedAt": "2030-01-03T12:00:00Z"}]}}
    
    mock_act_resp = MagicMock()
    mock_act_resp.status_code = 200
    mock_act_resp.json.return_value = {
        "_embedded": {
            "elements": [
                {
                    "createdAt": "2030-01-03T12:00:00Z",
                    "comment": {"raw": "Agent replied [Agent: analyst]"},
                    "_links": {"user": {"title": "Analist"}}
                }
            ]
        }
    }
    
    mock_get.side_effect = [mock_wp_resp, mock_act_resp]
    
    trigger_callback = MagicMock()
    update_callback = MagicMock()
    
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, update_callback)
    
    # Agent yorumu ignore edildigi icin callbacks cagirilmali
    trigger_callback.assert_not_called()
    update_callback.assert_not_called()
