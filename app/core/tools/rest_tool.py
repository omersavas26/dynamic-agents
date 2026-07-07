import requests
import logging
from typing import Type, Optional, Dict
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class RestInput(BaseModel):
    method: str = Field(description="HTTP Method (GET, POST, PUT, DELETE)")
    url: str = Field(description="The full URL to call")
    headers: Optional[Dict[str, str]] = Field(None, description="Optional headers as key-value pairs")
    json_body: Optional[Dict] = Field(None, description="Optional JSON body payload for POST/PUT")

logger = logging.getLogger("RequestsRestAPITool")
logger.setLevel(logging.DEBUG)

class RequestsRestAPITool(BaseTool):
    name: str = "requests_rest_api_tool"
    description: str = "Make HTTP requests to external APIs."
    args_schema: Type[BaseModel] = RestInput
    
    timeout: int = 15

    def set_context(self, agent_id: str, thread_id: str, check_interrupt_callback=None):
        object.__setattr__(self, 'check_interrupt_callback', check_interrupt_callback)

    def _run(self, method: str, url: str, headers: Optional[Dict[str, str]] = None, json_body: Optional[Dict] = None) -> str:
        import time
        import threading
        
        result_container = {}
        
        def target():
            try:
                method_upper = method.upper()
                logger.info(f"Executing Rest API {method_upper} to {url}")
                logger.debug(f"Headers: {headers}")
                if json_body:
                    logger.debug(f"JSON Body: {json_body}")
                    
                if method_upper == "GET":
                    response = requests.get(url, headers=headers, timeout=self.timeout)
                elif method_upper == "POST":
                    response = requests.post(url, headers=headers, json=json_body, timeout=self.timeout)
                elif method_upper == "PUT":
                    response = requests.put(url, headers=headers, json=json_body, timeout=self.timeout)
                elif method_upper == "DELETE":
                    response = requests.delete(url, headers=headers, timeout=self.timeout)
                else:
                    logger.warning(f"Unsupported HTTP method: {method_upper}")
                    result_container['error'] = f"Error: Unsupported HTTP method '{method_upper}'"
                    return
                    
                status = response.status_code
                logger.debug(f"Resp Status: {status}")
                logger.debug(f"Resp Body: {response.text[:500]}")
                
                try:
                    content = response.json()
                except:
                    content = response.text
                    
                result_container['result'] = f"Status: {status}\nResponse: {str(content)[:2000]}"
                
            except requests.exceptions.RequestException as e:
                logger.error(f"Request failed: {str(e)}", exc_info=True)
                result_container['error'] = f"Request failed: {str(e)}"
            except Exception as e:
                logger.error(f"Error executing request: {str(e)}", exc_info=True)
                result_container['error'] = f"Error executing request: {str(e)}"
                
        t = threading.Thread(target=target, daemon=True)
        t.start()
        
        start_time = time.time()
        
        while t.is_alive():
            if hasattr(self, 'check_interrupt_callback') and self.check_interrupt_callback and self.check_interrupt_callback():
                if method.upper() == "GET":
                    return "Execution interrupted by user message."
                # The request thread cannot be cancelled; a non-idempotent call may
                # still land on the server even though we abandon its result here.
                return (f"Execution interrupted by user message. WARNING: the {method.upper()} "
                        "request was already dispatched and may still complete on the server.")
                
            if time.time() - start_time > self.timeout + 2:  # Add 2 seconds grace period over requests timeout
                return f"Error: Request execution timed out after {self.timeout} seconds."
                
            t.join(0.1)
            
        if 'error' in result_container:
            return result_container['error']
        return result_container.get('result', "Unknown execution error.")

class RequestsRestAPIToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        tool = RequestsRestAPITool()
        tool.timeout = self.config.get("timeout", 15)
        return tool
