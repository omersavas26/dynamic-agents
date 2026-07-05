from typing import Type, Optional
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from duckduckgo_search import DDGS
import requests
from bs4 import BeautifulSoup
from .base import ToolFactoryBase

class WebInput(BaseModel):
    action: str = Field(description="'search' to search the web, 'scrape' to get text from a URL.")
    query: Optional[str] = Field(None, description="Search query or URL to scrape.")

class DuckDuckGoWebSearchTool(BaseTool):
    name = "duckduckgo_web_search_tool"
    description = "Search the internet or scrape text from a specific URL."
    args_schema: Type[BaseModel] = WebInput

    def _run(self, action: str, query: Optional[str] = None) -> str:
        if not query:
            return "Error: query is required."
            
        if action == "search":
            try:
                results = []
                with DDGS() as ddgs:
                    for r in ddgs.text(query, max_results=5):
                        results.append(f"Title: {r['title']}\nURL: {r['href']}\nBody: {r['body']}\n")
                return "\n".join(results) if results else "No results found."
            except Exception as e:
                return f"Error during web search: {str(e)}"
                
        elif action == "scrape":
            try:
                # Basic protection
                if not query.startswith("http"):
                    query = "https://" + query
                    
                response = requests.get(query, timeout=10)
                response.raise_for_status()
                
                soup = BeautifulSoup(response.text, "html.parser")
                # Remove scripts and styles
                for script in soup(["script", "style"]):
                    script.extract()
                    
                text = soup.get_text(separator=' ', strip=True)
                # Limit to first 5000 chars to avoid token explosion
                return text[:5000] + ("..." if len(text) > 5000 else "")
            except Exception as e:
                return f"Error during scraping: {str(e)}"
                
        return f"Error: Unknown action '{action}'."

class DuckDuckGoWebSearchToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        return DuckDuckGoWebSearchTool()
