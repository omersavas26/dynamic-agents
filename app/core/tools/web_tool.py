from typing import Type, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
import warnings
warnings.filterwarnings("ignore", category=RuntimeWarning, module="duckduckgo_search")
from duckduckgo_search import DDGS
import requests
import logging
from bs4 import BeautifulSoup
from .base import ToolFactoryBase

class WebInput(BaseModel):
    action: str = Field(description="'search' to search the web, 'scrape' to get text from a URL.")
    query: Optional[str] = Field(None, description="Search query or URL to scrape.")

logger = logging.getLogger("DuckDuckGoWebSearchTool")
logger.setLevel(logging.DEBUG)

class DuckDuckGoWebSearchTool(BaseTool):
    name: str = "duckduckgo_web_search_tool"
    description: str = "Search the internet or scrape text from a specific URL."
    args_schema: Type[BaseModel] = WebInput

    def _run(self, action: str, query: Optional[str] = None) -> str:
        if not query:
            return "Error: query is required."
            
        if action == "search":
            try:
                logger.info(f"Executing Web Search for: {query}")
                results = []
                ddgs = DDGS()
                for r in ddgs.text(query, max_results=5):
                    results.append(f"Title: {r['title']}\nURL: {r['href']}\nBody: {r['body']}\n")
                logger.debug(f"Found {len(results)} results")
                return "\n".join(results) if results else "No results found."
            except Exception as e:
                logger.error(f"Error during web search: {e}", exc_info=True)
                return f"Error during web search: {str(e)}"
                
        elif action == "scrape":
            try:
                # Basic protection
                if not query.startswith("http"):
                    query = "https://" + query
                    
                logger.info(f"Executing Web Scrape for: {query}")
                logger.debug(f"Req: GET {query}")
                response = requests.get(query, timeout=10)
                logger.debug(f"Resp: {response.status_code}")
                response.raise_for_status()
                
                soup = BeautifulSoup(response.text, "html.parser")
                # Remove scripts and styles
                for script in soup(["script", "style"]):
                    script.extract()
                    
                text = soup.get_text(separator=' ', strip=True)
                logger.debug(f"Scraped {len(text)} chars from {query}")
                # Limit to first 5000 chars to avoid token explosion
                return text[:5000] + ("..." if len(text) > 5000 else "")
            except Exception as e:
                logger.error(f"Error during scraping: {e}", exc_info=True)
                return f"Error during scraping: {str(e)}"
                
        logger.warning(f"Unknown action: {action}")
        return f"Error: Unknown action '{action}'."

class DuckDuckGoWebSearchToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        return DuckDuckGoWebSearchTool()
