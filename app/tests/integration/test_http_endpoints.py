import pytest

def test_trigger_endpoint_accepts_request(client, mock_llm_provider, clean_memory):
    """
    TestClient ile /trigger endpointine istek atılır,
    202 dönmesi ve thread_id üretmesi beklenir.
    """
    response = client.post(
        "/api/v1/agent/test/trigger", 
        json={"instruction": "Hello Agent"}
    )
    
    assert response.status_code == 202
    data = response.json()
    assert data["status"] == "accepted"
    assert "thread_id" in data
    
    # Yeni thread sisteme kaydedilmiş mi?
    thread_id = data["thread_id"]
    
    # 2. GET /threads endpoint kontrolü
    list_res = client.get("/api/v1/agent/test/threads")
    assert list_res.status_code == 200
    list_data = list_res.json()
    assert thread_id in list_data["threads"]
    
    # Statüsünün starting, running veya ended olması kabul edilebilir (asenkron olduğu için)
    assert list_data["threads"][thread_id]["status"] in ["starting", "running", "ended"]

def test_trigger_invalid_agent(client):
    """
    Bilinmeyen bir ajan çağrıldığında 404 dönmeli.
    """
    response = client.post(
        "/api/v1/agent/bilinmeyen_ajan/trigger", 
        json={"test": 123}
    )
    assert response.status_code == 404
