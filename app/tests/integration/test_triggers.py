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


@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_multi_wp_comments_not_lost(mock_get, clean_agent_state):
    """
    Bulgu 3: Ayni cycle'da birden fazla WP guncellendiginde, last_checked'in dongu
    icinde mutasyonu yuzunden eski WP'lerin yorumlari KALICI kayboluyordu.
    Artik iki WP'nin yorumu da update_callback'e ulasmali.
    """
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project"}

    os.makedirs(os.path.join("agents", agent_id), exist_ok=True)
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({
            "100": {"thread_id": "thread_100", "retry_count": 0},
            "200": {"thread_id": "thread_200", "retry_count": 0},
        }, f)
    with open(os.path.join("agents", agent_id, "op_poller_state.json"), "w") as f:
        json.dump({"last_checked": "2030-01-01T00:00:00Z"}, f)

    # WP'ler updatedAt'e gore AZALAN sirali doner (200 daha yeni)
    mock_wp_resp = MagicMock()
    mock_wp_resp.status_code = 200
    mock_wp_resp.json.return_value = {"_embedded": {"elements": [
        {"id": 200, "subject": "Newer Task", "updatedAt": "2030-01-02T12:00:00Z"},
        {"id": 100, "subject": "Older Task", "updatedAt": "2030-01-02T09:00:00Z"},
    ]}}

    def act_resp(comment, created):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"_embedded": {"elements": [{
            "createdAt": created,
            "comment": {"raw": comment},
            "_links": {"user": {"title": "PM User"}},
        }]}}
        return resp

    mock_get.side_effect = [
        mock_wp_resp,
        act_resp("Comment on newer task", "2030-01-02T12:00:00Z"),
        act_resp("Comment on older task", "2030-01-02T09:00:00Z"),
    ]

    trigger_callback = MagicMock()
    update_callback = MagicMock(side_effect=lambda a, t, p: t)

    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, update_callback)

    assert update_callback.call_count == 2
    payloads = [c[0][2] for c in update_callback.call_args_list]
    assert any("Comment on newer task" in p for p in payloads)
    assert any("Comment on older task" in p for p in payloads)

    # Cycle sonunda gorulen en yeni damga yazilmali (yorumlar bir daha kacamaz)
    with open(os.path.join("agents", agent_id, "op_poller_state.json")) as f:
        assert json.load(f)["last_checked"] == "2030-01-02T12:00:00Z"


@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_retry_carries_context_and_gives_up(mock_get, clean_agent_state):
    """
    Bulgu 16: retry payload'i gorev basligi + son hatayi tasimali;
    max_retries asiminda mapping'e kalici gave_up isareti yazilmali.
    """
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project", "max_retries": 2}

    os.makedirs(os.path.join("agents", agent_id), exist_ok=True)
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({"100": {"thread_id": "failed_thread", "retry_count": 0, "subject": "Kirik gorev"}}, f)

    thread_dir = os.path.join("agents", agent_id, "memory", "failed_thread")
    os.makedirs(thread_dir, exist_ok=True)
    with open(os.path.join(thread_dir, "details.json"), "w") as f:
        json.dump({"status": "failed", "errors": [{"timestamp": "t", "error": "ValueError: patlama"}]}, f)

    empty_resp = MagicMock()
    empty_resp.status_code = 200
    empty_resp.json.return_value = {"_embedded": {"elements": []}}
    mock_get.return_value = empty_resp

    trigger_callback = MagicMock(return_value="retry_thread_1")
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, MagicMock())

    trigger_callback.assert_called_once()
    payload = trigger_callback.call_args[0][2]
    assert "Kirik gorev" in payload
    assert "ValueError: patlama" in payload

    with open(os.path.join("agents", agent_id, "op_thread_mapping.json")) as f:
        assert json.load(f)["100"]["retry_count"] == 1

    # Limit dolduysa: gave_up isaretlenmeli ve yeni deneme yapilmamali
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({"100": {"thread_id": "failed_thread", "retry_count": 2, "subject": "Kirik gorev"}}, f)
    trigger_callback.reset_mock()
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, MagicMock())
    trigger_callback.assert_not_called()
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json")) as f:
        assert json.load(f)["100"]["gave_up"] is True

    # gave_up sonrasi da tekrar denenmemeli
    trigger_callback.reset_mock()
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, MagicMock())
    trigger_callback.assert_not_called()


@pytest.mark.asyncio
@patch("core.triggers.openproject_poller.requests.get")
async def test_poller_does_not_retry_step_limit_reached(mock_get, clean_agent_state):
    """Bulgu 17: step_limit_reached failed sayilip sifirdan retry edilmemeli."""
    agent_id = clean_agent_state
    poller_config = {"base_url": "http://mock.op.com", "project": "mock-project"}

    os.makedirs(os.path.join("agents", agent_id), exist_ok=True)
    with open(os.path.join("agents", agent_id, "op_thread_mapping.json"), "w") as f:
        json.dump({"100": {"thread_id": "limited_thread", "retry_count": 0, "subject": "Buyuk gorev"}}, f)

    thread_dir = os.path.join("agents", agent_id, "memory", "limited_thread")
    os.makedirs(thread_dir, exist_ok=True)
    with open(os.path.join(thread_dir, "details.json"), "w") as f:
        json.dump({"status": "step_limit_reached", "errors": []}, f)

    empty_resp = MagicMock()
    empty_resp.status_code = 200
    empty_resp.json.return_value = {"_embedded": {"elements": []}}
    mock_get.return_value = empty_resp

    trigger_callback = MagicMock()
    await execute_openproject_poller(agent_id, {}, poller_config, trigger_callback, MagicMock())
    trigger_callback.assert_not_called()
