import os
import requests
import logging
from typing import Type, Optional, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class OpenProjectInput(BaseModel):
    action: str = Field(description="'get_task', 'update_task', 'add_comment'")
    task_id: Optional[int] = Field(None, description="The ID of the work package")
    assignee_id: Optional[int] = Field(None, description="ID of the user to assign (e.g., your own user ID)")
    status_id: Optional[int] = Field(None, description="ID of the status to set")
    comment: Optional[str] = Field(None, description="The comment text to add")
    attachment_path: Optional[str] = Field(None, description="Optional relative path (from workspace) of a file to attach")

logger = logging.getLogger("OpenProjectTool")
logger.setLevel(logging.DEBUG)

class OpenProjectTool(BaseTool):
    name: str = "open_project_tool"
    description: str = "Useful for interacting with OpenProject (get_task, update_task, add_comment)."
    args_schema: Type[BaseModel] = OpenProjectInput
    
    # Internal config
    api_url: str = ""
    api_key: str = ""
    agent_id: str = "unknown"
    thread_id: str = "unknown"

    def set_context(self, agent_id: str, thread_id: str, **kwargs):
        self.agent_id = agent_id
        self.thread_id = thread_id

    def _get_isolated_path(self) -> str:
        import os
        path = os.path.abspath(os.path.join("agents", self.agent_id, "memory", self.thread_id, "workspace"))
        os.makedirs(path, exist_ok=True)
        return path

    def _run(self, action: str, task_id: Optional[int] = None, assignee_id: Optional[int] = None, status_id: Optional[int] = None, comment: Optional[str] = None, attachment_path: Optional[str] = None) -> str:
        """Use the tool."""
        if not self.api_key:
            return "Error: OpenProject API Key is missing."
            
        base_url = f"{self.api_url.rstrip('/')}/api/v3"
        auth = ("apikey", self.api_key)
        headers = {"Content-Type": "application/json"}
        
        try:
            logger.info(f"Executing action '{action}' on Task ID {task_id}")
            if action == "get_task":
                if not task_id:
                    return "Error: task_id is required."
                
                url = f"{base_url}/work_packages/{task_id}"
                logger.debug(f"Req: GET {url}")
                resp = requests.get(url, auth=auth, headers=headers)
                logger.debug(f"Resp: {resp.status_code} - {resp.text[:200]}")
                resp.raise_for_status()
                data = resp.json()
                
                # Get comments
                act_url = f"{base_url}/work_packages/{task_id}/activities"
                logger.debug(f"Req: GET {act_url}")
                activities_resp = requests.get(act_url, auth=auth, headers=headers)
                logger.debug(f"Resp: {activities_resp.status_code}")
                
                comments = []
                if activities_resp.status_code == 200:
                    for act in activities_resp.json().get("_embedded", {}).get("elements", []):
                        if "comment" in act and act["comment"].get("raw"):
                            user = act.get('_links', {}).get('user', {}).get('title', 'Unknown')
                            comments.append(f"Comment by {user}: {act['comment']['raw']}")
                
                subject = data.get('subject')
                desc = data.get('description', {}).get('raw', 'No description')
                status = data.get('_links', {}).get('status', {}).get('title')
                
                output = f"Task ID: {task_id}\nSubject: {subject}\nDescription: {desc}\nStatus: {status}\n\nComments:\n"
                output += "\n".join(comments) if comments else "No comments yet."
                logger.info(f"Successfully retrieved Task ID {task_id}")
                return output

            elif action == "add_comment":
                if not task_id or not comment:
                    return "Error: task_id and comment are required."
                
                if attachment_path:
                    import mimetypes
                    import json
                    full_att_path = os.path.join(self._get_isolated_path(), attachment_path)
                    if os.path.exists(full_att_path):
                        att_api_url = f"{base_url}/work_packages/{task_id}/attachments"
                        filename = os.path.basename(full_att_path)
                        mime_type, _ = mimetypes.guess_type(full_att_path)
                        if not mime_type: mime_type = "text/markdown"
                        
                        try:
                            metadata = {
                                "fileName": filename,
                                "description": {"raw": "Attached by AI Agent"}
                            }
                            with open(full_att_path, "rb") as f:
                                files = {
                                    'metadata': (None, json.dumps(metadata), 'application/json'),
                                    'file': (filename, f, mime_type)
                                }
                                logger.debug(f"Req: POST {att_api_url} (Attachment upload)")
                                att_resp = requests.post(att_api_url, auth=auth, files=files)
                                att_resp.raise_for_status()
                                logger.info(f"Attachment {filename} uploaded successfully.")
                                
                                att_data = att_resp.json()
                                download_url = att_data.get("_links", {}).get("downloadLocation", {}).get("href")
                                if download_url:
                                    full_download_url = f"{self.api_url.rstrip('/')}{download_url}"
                                    comment += f"\n\n**Eklenen Rapor Dosyası (İndir):** [{filename}]({full_download_url})"
                        except Exception as e:
                            logger.error(f"Failed to upload attachment: {e}")
                            return f"Failed to upload attachment: {str(e)}"
                    else:
                        return f"Error: Attachment path {attachment_path} does not exist."

                url = f"{base_url}/work_packages/{task_id}/activities"
                
                payload = {
                    "comment": {"raw": comment}
                }
                logger.debug(f"Req: POST {url} Payload: {payload}")
                update_resp = requests.post(url, auth=auth, headers=headers, json=payload)
                logger.debug(f"Resp: {update_resp.status_code} - {update_resp.text[:200]}")
                update_resp.raise_for_status()
                logger.info("Comment added successfully.")
                return "Comment added successfully."
                
            elif action == "update_task":
                if not task_id:
                    return "Error: task_id is required."
                    
                url = f"{base_url}/work_packages/{task_id}"
                logger.debug(f"Req (Lock Version): GET {url}")
                task_resp = requests.get(url, auth=auth, headers=headers)
                task_resp.raise_for_status()
                lock_version = task_resp.json().get("lockVersion")
                
                payload = {"lockVersion": lock_version}
                if assignee_id:
                    payload["_links"] = {"assignee": {"href": f"/api/v3/users/{assignee_id}"}}
                if status_id:
                    if "_links" not in payload: payload["_links"] = {}
                    payload["_links"]["status"] = {"href": f"/api/v3/statuses/{status_id}"}
                    
                logger.debug(f"Req: PATCH {url} Payload: {payload}")
                update_resp = requests.patch(url, auth=auth, headers=headers, json=payload)
                logger.debug(f"Resp: {update_resp.status_code} - {update_resp.text[:200]}")
                update_resp.raise_for_status()
                logger.info("Task updated successfully.")
                return "Task updated successfully."
            
            else:
                logger.warning(f"Unknown action requested: {action}")
                return f"Error: Unknown action '{action}'"
                
        except requests.exceptions.RequestException as req_err:
            logger.error(f"HTTP Request Error: {req_err}", exc_info=True)
            return f"Error executing HTTP request: {req_err}"
        except Exception as e:
            logger.error(f"Error executing tool action '{action}': {e}", exc_info=True)
            return f"Error: {str(e)}"

class OpenProjectToolFactory(ToolFactoryBase):
    """Factory to create the OpenProject tool based on JSON config."""
    
    def create_tool(self) -> BaseTool:
        url = self.config.get("url", "http://localhost:8080")
        
        api_key = self.config.get("api_key")
        if not api_key:
            api_key_env = self.config.get("api_key_env_var", "OPENPROJECT_API_KEY")
            api_key = os.getenv(api_key_env, "")
        
        tool = OpenProjectTool()
        tool.api_url = url
        tool.api_key = api_key
        return tool
