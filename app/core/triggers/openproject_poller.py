import os
import json
import logging
from datetime import datetime
import requests

# Configure logger for this module
logger = logging.getLogger("OpenProjectPoller")
logger.setLevel(logging.DEBUG)
# Ensure basic config is set so logs appear in standard output
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

async def execute_openproject_poller(agent_id: str, config: dict, poller_config: dict, trigger_callback, update_callback):
    base_url = poller_config.get("base_url")
    project_name = poller_config.get("project")
    api_key_env = poller_config.get("api_key_env_var", "OPENPROJECT_API_KEY")
    api_key = os.getenv(api_key_env, "")
    
    if not api_key or not base_url:
        logger.error(f"Missing API Key or Base URL for OpenProject poller on agent {agent_id}")
        return

    logger.info(f"OpenProjectPoller triggered for agent: {agent_id} on project: {project_name}")
    
    state_dir = os.path.join("agents", agent_id)
    os.makedirs(state_dir, exist_ok=True)
    state_path = os.path.join(state_dir, "op_poller_state.json")
    mapping_path = os.path.join(state_dir, "op_thread_mapping.json")
    
    last_checked = "2020-01-01T00:00:00Z"
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                state_data = json.load(f)
                last_checked = state_data.get("last_checked", last_checked)
        except Exception as e:
            logger.warning(f"Could not read state file: {e}")
            
    thread_mapping = {}
    if os.path.exists(mapping_path):
        try:
            with open(mapping_path, "r", encoding="utf-8") as f:
                thread_mapping = json.load(f)
        except Exception as e:
            logger.warning(f"Could not read thread mapping file: {e}")
    
    current_time = datetime.utcnow().isoformat() + "Z"
    auth = ("apikey", api_key)
    
    # Using sortBy instead of filters to avoid operator compatibility issues
    # Fetch latest 50 work packages sorted by updatedAt descending
    import urllib.parse
    sort_by = urllib.parse.quote('[["updatedAt","desc"]]')
    url = f"{base_url.rstrip('/')}/api/v3/projects/{project_name}/work_packages?sortBy={sort_by}&pageSize=50"
    
    try:
        logger.debug(f"Req: GET {url}")
        resp = requests.get(url, auth=auth)
        logger.debug(f"Resp: {resp.status_code} - {resp.text[:200]}")
        
        if resp.status_code == 200:
            wps = resp.json().get("_embedded", {}).get("elements", [])
            
            # Filter locally since they are sorted descending
            recent_wps = []
            for wp in wps:
                if wp.get("updatedAt", "") > last_checked:
                    recent_wps.append(wp)
                else:
                    break # Since it's descending, no older ones will match
            
            logger.info(f"Fetched {len(wps)} packages. Found {len(recent_wps)} work packages updated since {last_checked}")
            
            for wp in recent_wps:
                updated_at = wp.get("updatedAt", "")
                if updated_at > last_checked:
                    last_checked = updated_at

                assignee_id = poller_config.get("assignee_id")
                if assignee_id is not None:
                    task_assignee_href = wp.get("_links", {}).get("assignee", {}).get("href", "")
                    if f"/api/v3/users/{assignee_id}" != task_assignee_href:
                        continue

                wp_id = str(wp["id"])
                subject = wp["subject"]
                
                # Fetch activities
                act_url = f"{base_url.rstrip('/')}/api/v3/work_packages/{wp_id}/activities"
                logger.debug(f"Req: GET {act_url}")
                act_resp = requests.get(act_url, auth=auth)
                logger.debug(f"Resp: {act_resp.status_code}")
                
                new_updates = []
                if act_resp.status_code == 200:
                    acts = act_resp.json().get("_embedded", {}).get("elements", [])
                    for act in acts:
                        act_time = act.get("createdAt", act.get("updatedAt", ""))
                        if act_time >= last_checked and "comment" in act and act["comment"].get("raw"):
                            user = act.get("_links", {}).get("user", {}).get("title", "Unknown")
                            raw_comment = act["comment"]["raw"]
                            if "Analist" not in user and "dynamic-agents" not in user and "[Agent:" not in raw_comment:
                                new_updates.append(f"Comment from {user}: {raw_comment}")
                
                if wp_id not in thread_mapping:
                    payload = f"Yeni Görev veya Güncelleme! Task ID: {wp_id}\nKonu: {subject}\n"
                    if new_updates:
                        payload += "\n".join(new_updates)
                    thread_id = trigger_callback(agent_id, config, payload)
                    thread_mapping[wp_id] = {"thread_id": thread_id, "retry_count": 0}
                    logger.info(f"Triggered NEW thread {thread_id} for WP {wp_id}.")
                else:
                    mapping_entry = thread_mapping[wp_id]
                    if isinstance(mapping_entry, str):
                        thread_id = mapping_entry
                        retry_count = 0
                    else:
                        thread_id = mapping_entry.get("thread_id")
                        
                    if new_updates:
                        payload = f"Task #{wp_id} ('{subject}') için yeni güncellemeler:\n" + "\n".join(new_updates)
                        if update_callback:
                            new_tid = update_callback(agent_id, thread_id, payload)
                            if new_tid and new_tid != thread_id and new_tid != "injected":
                                thread_mapping[wp_id] = {"thread_id": new_tid, "retry_count": 0}
                                logger.info(f"Spawned new thread {new_tid} for updates on WP {wp_id} (memory copied).")
                            else:
                                logger.info(f"Injected update to thread {thread_id} for WP {wp_id}.")
            
            # BAĞIMSIZ RETRY KONTROLÜ (Güncellenmemiş WP'ler dahil tüm fail edenleri tarar)
            max_retries = poller_config.get("max_retries", 3)
            for m_wp_id, mapping_entry in list(thread_mapping.items()):
                if isinstance(mapping_entry, str):
                    m_thread_id = mapping_entry
                    m_retry_count = 0
                else:
                    m_thread_id = mapping_entry.get("thread_id")
                    m_retry_count = mapping_entry.get("retry_count", 0)
                
                m_thread_state_path = os.path.join("agents", agent_id, "memory", m_thread_id, "details.json")
                m_status = "unknown"
                if os.path.exists(m_thread_state_path):
                    try:
                        with open(m_thread_state_path, "r", encoding="utf-8") as f:
                            thread_data = json.load(f)
                            m_status = thread_data.get("status", "unknown")
                    except Exception:
                        pass
                
                if m_status == "failed" and m_retry_count < max_retries:
                    logger.warning(f"Thread {m_thread_id} for WP {m_wp_id} FAILED independently. Retrying... ({m_retry_count + 1}/{max_retries})")
                    payload = f"Önceki deneme başarısız oldu. Yeniden deneniyor! Görev ID: {m_wp_id}"
                    new_thread_id = trigger_callback(agent_id, config, payload)
                    thread_mapping[m_wp_id] = {"thread_id": new_thread_id, "retry_count": m_retry_count + 1}
                    logger.info(f"Triggered RETRY thread {new_thread_id} for WP {m_wp_id}.")
            
            # YALNIZCA BAŞARILI OLDUYSA STATE'İ GÜNCELLE
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump({"last_checked": current_time}, f)
            with open(mapping_path, "w", encoding="utf-8") as f:
                json.dump(thread_mapping, f)
                            
    except Exception as e:
        logger.error(f"OP Poller error: {e}", exc_info=True)
        

