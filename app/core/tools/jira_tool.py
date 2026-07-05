import os
from typing import Type, Optional, Dict, Any
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from .base import ToolFactoryBase

class JiraInput(BaseModel):
    action: str = Field(description="The action to perform: 'get_issue', 'create_issue', 'add_comment'")
    issue_key: Optional[str] = Field(None, description="The issue key (e.g. PROJ-123) for get_issue or add_comment")
    project_key: Optional[str] = Field(None, description="The project key for create_issue")
    summary: Optional[str] = Field(None, description="The summary for create_issue")
    description: Optional[str] = Field(None, description="The description for create_issue or comment body for add_comment")
    issue_type: Optional[str] = Field("Task", description="The issue type for create_issue")

class JiraTool(BaseTool):
    name: str = "jira_tool"
    description: str = "Useful for interacting with Jira (get_issue, create_issue, add_comment)."
    args_schema: Type[BaseModel] = JiraInput
    
    # Internal config
    server_url: str = ""
    email: str = ""
    api_token: str = ""

    def _run(self, action: str, issue_key: Optional[str] = None, project_key: Optional[str] = None, summary: Optional[str] = None, description: Optional[str] = None, issue_type: str = "Task") -> str:
        """Use the tool."""
        try:
            from jira import JIRA
            if not self.server_url or not self.api_token:
                return "Error: Jira server URL or API token is missing."
                
            # If email is provided, it's Jira Cloud. If not, it might be Jira Server using PAT.
            if self.email:
                jira = JIRA(server=self.server_url, basic_auth=(self.email, self.api_token))
            else:
                jira = JIRA(server=self.server_url, token_auth=self.api_token)
                
            if action == "get_issue":
                if not issue_key:
                    return "Error: issue_key is required for get_issue."
                issue = jira.issue(issue_key)
                return f"Issue {issue.key}: {issue.fields.summary}\nDescription: {issue.fields.description}\nStatus: {issue.fields.status.name}"
                
            elif action == "create_issue":
                if not project_key or not summary:
                    return "Error: project_key and summary are required for create_issue."
                issue_dict = {
                    'project': {'key': project_key},
                    'summary': summary,
                    'description': description or "",
                    'issuetype': {'name': issue_type},
                }
                new_issue = jira.create_issue(fields=issue_dict)
                return f"Created issue {new_issue.key}"
                
            elif action == "add_comment":
                if not issue_key or not description:
                    return "Error: issue_key and description (as comment body) are required for add_comment."
                jira.add_comment(issue_key, description)
                return f"Comment added to {issue_key}"
                
            else:
                return f"Error: Unknown action '{action}'"
                
        except Exception as e:
            return f"Jira Tool Error: {str(e)}"

class JiraToolFactory(ToolFactoryBase):
    """Factory to create the Jira tool based on JSON config."""
    
    def create_tool(self) -> BaseTool:
        url = self.config.get("server_url", "")
        email = self.config.get("email", "")
        
        api_token = self.config.get("api_token")
        if not api_token:
            api_token_env = self.config.get("api_token_env_var", "JIRA_API_TOKEN")
            api_token = os.getenv(api_token_env, "")
        
        tool = JiraTool()
        tool.server_url = url
        tool.email = email
        tool.api_token = api_token
        return tool
