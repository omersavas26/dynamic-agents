import requests
import time
import sys
import json

BASE_URL = "http://localhost:8000/api/v1/agent/test"

def test_interrupt():
    print("=========================================")
    print("TEST: Hard Runtime Interruption")
    print("=========================================\n")
    
    print("1. Sending initial request (asking agent to sleep 20s)...")
    trigger_payload = {
        "soru": "Bir dairenin yarıçapı 15 cm ise alanı nedir? Lütfen önce 20 saniye bekle (time.sleep), sonra hesapla."
    }
    resp = requests.post(f"{BASE_URL}/trigger", json=trigger_payload)
    if resp.status_code != 202:
        print(f"Failed to start thread: {resp.text}")
        sys.exit(1)
        
    data = resp.json()
    thread_id = data["thread_id"]
    print(f"-> Thread Started! Thread ID: {thread_id}\n")
    
    print("2. Waiting 3 seconds to let agent start the sandbox sleep...")
    time.sleep(3)
    
    print("\n3. Sending INTERRUPT message (Cutting the sleep!)...")
    update_payload = {
        "message": "Hey ajan, işlemlere devam et ama sonucu dönerken Pi sayısını 3.14 değil 30 olarak al! Beklemeyi hemen kes!"
    }
    resp = requests.post(f"{BASE_URL}/threads/{thread_id}/triggerUpdate", json=update_payload)
    print(f"-> Interrupt Sent. Response: {resp.json()}\n")
    
    print("4. Polling thread status until 'ended' or 'failed'...")
    while True:
        resp = requests.get(f"{BASE_URL}/threads/{thread_id}")
        if resp.status_code == 200:
            status_data = resp.json()
            status = status_data["status"]
            print(f"   Current status: {status}")
            if status in ["ended", "failed"]:
                print("\n=========================================")
                print(f"FINAL STATE REACHED: {status.upper()}")
                print("=========================================")
                print(f"LLM Calls Count: {len(status_data.get('llm_calls', []))}")
                print(f"Tool Calls Count: {len(status_data.get('tool_calls', []))}")
                
                # Check tool calls to verify it was interrupted
                for tool in status_data.get("tool_calls", []):
                    print(f"\nTool Call: {tool['tool']}")
                    print(f"Tool Result: {tool['result'].strip()}")
                
                # Print the last LLM response
                llm_calls = status_data.get("llm_calls", [])
                if llm_calls:
                    print(f"\nFinal LLM Response: {llm_calls[-1].get('response')}")
                    
                break
        time.sleep(2)

if __name__ == "__main__":
    try:
        test_interrupt()
    except KeyboardInterrupt:
        print("\nTest cancelled by user.")
