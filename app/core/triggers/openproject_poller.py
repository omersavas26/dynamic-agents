import os
import json
import asyncio
import logging
import urllib.parse
from datetime import datetime
import requests

logger = logging.getLogger("OpenProjectPoller")
logger.setLevel(logging.DEBUG)

DEFAULT_HTTP_TIMEOUT = 10

# Statuses the poller must NOT blindly retry: step_limit_reached means the task
# is too big for max_steps, restarting it from scratch would just burn tokens.
RETRYABLE_STATUS = "failed"


def _normalize_mapping_entry(entry):
    if isinstance(entry, str):
        return {"thread_id": entry, "retry_count": 0}
    return entry


def _read_thread_details(agent_id: str, thread_id: str) -> dict:
    path = os.path.join("agents", agent_id, "memory", thread_id, "details.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            logger.warning(f"Could not parse details.json for thread {thread_id}")
    return {}


async def execute_openproject_poller(agent_id: str, config: dict, poller_config: dict, trigger_callback, update_callback):
    base_url = poller_config.get("base_url")
    project_name = poller_config.get("project")
    api_key_env = poller_config.get("api_key_env_var", "OPENPROJECT_API_KEY")
    api_key = os.getenv(api_key_env, "")
    http_timeout = poller_config.get("http_timeout", DEFAULT_HTTP_TIMEOUT)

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

    # "since" is the immutable watermark of the previous cycle; every comparison in
    # this cycle uses it. "max_seen" collects the newest updatedAt actually processed,
    # so comments on older WPs in the same cycle can never be skipped.
    since = last_checked
    max_seen = since
    current_time = datetime.utcnow().isoformat() + "Z"
    auth = ("apikey", api_key)

    # Using sortBy instead of filters to avoid operator compatibility issues
    # Fetch latest 50 work packages sorted by updatedAt descending
    sort_by = urllib.parse.quote('[["updatedAt","desc"]]')
    url = f"{base_url.rstrip('/')}/api/v3/projects/{project_name}/work_packages?sortBy={sort_by}&pageSize=50"

    try:
        logger.debug(f"Req: GET {url}")
        # Blocking I/O is pushed to a worker thread so the uvicorn event loop
        # (and every API endpoint) stays responsive even if OpenProject hangs.
        resp = await asyncio.to_thread(requests.get, url, auth=auth, timeout=http_timeout)
        logger.debug(f"Resp: {resp.status_code} - {resp.text[:200]}")

        if resp.status_code == 200:
            wps = resp.json().get("_embedded", {}).get("elements", [])

            # Filter locally since they are sorted descending
            recent_wps = []
            for wp in wps:
                if wp.get("updatedAt", "") > since:
                    recent_wps.append(wp)
                else:
                    break # Since it's descending, no older ones will match

            if len(recent_wps) == len(wps) == 50:
                logger.warning("Poller page is full (50 WPs all updated since last check); older updates may be missed this cycle.")

            logger.info(f"Fetched {len(wps)} packages. Found {len(recent_wps)} work packages updated since {since}")

            for wp in recent_wps:
                updated_at = wp.get("updatedAt", "")
                if updated_at > max_seen:
                    max_seen = updated_at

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
                act_resp = await asyncio.to_thread(requests.get, act_url, auth=auth, timeout=http_timeout)
                logger.debug(f"Resp: {act_resp.status_code}")

                new_updates = []
                if act_resp.status_code == 200:
                    acts = act_resp.json().get("_embedded", {}).get("elements", [])
                    for act in acts:
                        act_time = act.get("createdAt", act.get("updatedAt", ""))
                        if act_time >= since and "comment" in act and act["comment"].get("raw"):
                            user = act.get("_links", {}).get("user", {}).get("title", "Unknown")
                            raw_comment = act["comment"]["raw"]
                            if "Analist" not in user and "dynamic-agents" not in user and "[Agent:" not in raw_comment:
                                new_updates.append(f"Comment from {user}: {raw_comment}")

                if wp_id not in thread_mapping:
                    payload = f"Yeni Görev veya Güncelleme! Task ID: {wp_id}\nKonu: {subject}\n"
                    if new_updates:
                        payload += "\n".join(new_updates)
                    thread_id = trigger_callback(agent_id, config, payload)
                    thread_mapping[wp_id] = {"thread_id": thread_id, "retry_count": 0, "subject": subject}
                    logger.info(f"Triggered NEW thread {thread_id} for WP {wp_id}.")
                else:
                    mapping_entry = _normalize_mapping_entry(thread_mapping[wp_id])
                    mapping_entry["subject"] = subject
                    thread_mapping[wp_id] = mapping_entry
                    thread_id = mapping_entry.get("thread_id")

                    if new_updates:
                        payload = f"Task #{wp_id} ('{subject}') için yeni güncellemeler:\n" + "\n".join(new_updates)
                        if update_callback:
                            new_tid = update_callback(agent_id, thread_id, payload)
                            if new_tid and new_tid != thread_id and new_tid != "injected":
                                thread_mapping[wp_id] = {"thread_id": new_tid, "retry_count": 0, "subject": subject}
                                logger.info(f"Spawned new thread {new_tid} for updates on WP {wp_id}.")
                            else:
                                logger.info(f"Injected update to thread {thread_id} for WP {wp_id}.")

            # BAĞIMSIZ RETRY KONTROLÜ (Güncellenmemiş WP'ler dahil tüm fail edenleri tarar)
            max_retries = poller_config.get("max_retries", 3)
            for m_wp_id, raw_entry in list(thread_mapping.items()):
                mapping_entry = _normalize_mapping_entry(raw_entry)
                thread_mapping[m_wp_id] = mapping_entry

                if mapping_entry.get("gave_up"):
                    continue

                m_thread_id = mapping_entry.get("thread_id")
                m_retry_count = mapping_entry.get("retry_count", 0)
                m_subject = mapping_entry.get("subject", "")

                thread_data = _read_thread_details(agent_id, m_thread_id)
                m_status = thread_data.get("status", "unknown")

                if m_status != RETRYABLE_STATUS:
                    continue

                if m_retry_count < max_retries:
                    errors = thread_data.get("errors", [])
                    last_error = errors[-1].get("error", "") if errors else "Bilinmiyor"
                    logger.warning(f"Thread {m_thread_id} for WP {m_wp_id} FAILED independently. Retrying... ({m_retry_count + 1}/{max_retries})")
                    payload = (
                        f"Önceki deneme başarısız oldu, yeniden deneniyor ({m_retry_count + 1}/{max_retries}).\n"
                        f"Görev ID: {m_wp_id}\n"
                        f"Konu: {m_subject}\n"
                        f"Önceki hata: {last_error[:500]}"
                    )
                    new_thread_id = trigger_callback(agent_id, config, payload)
                    thread_mapping[m_wp_id] = {"thread_id": new_thread_id, "retry_count": m_retry_count + 1, "subject": m_subject}
                    logger.info(f"Triggered RETRY thread {new_thread_id} for WP {m_wp_id}.")
                else:
                    mapping_entry["gave_up"] = True
                    logger.error(f"WP {m_wp_id} exceeded max_retries ({max_retries}); giving up permanently (gave_up=true).")

            # YALNIZCA BAŞARILI OLDUYSA STATE'İ GÜNCELLE
            # max_seen (işlenen en yeni damga) yazılır ki fetch ile yazma arasında
            # gelen güncellemeler bir sonraki cycle'da kaçmasın.
            new_last_checked = max_seen if max_seen > since else current_time
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump({"last_checked": new_last_checked}, f)
            with open(mapping_path, "w", encoding="utf-8") as f:
                json.dump(thread_mapping, f)

    except Exception as e:
        logger.error(f"OP Poller error: {e}", exc_info=True)
