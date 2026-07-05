from typing import Type
from pydantic import BaseModel, Field
from langchain_core.tools import BaseTool
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from .base import ToolFactoryBase

class SQLInput(BaseModel):
    query: str = Field(description="The read-only SQL query to execute.")

class SQLAlchemyDatabaseTool(BaseTool):
    name: str = "sqlalchemy_database_tool"
    description: str = "Execute read-only SQL queries on the configured database."
    args_schema: Type[BaseModel] = SQLInput
    
    connection_string: str = ""

    def _run(self, query: str) -> str:
        if not self.connection_string:
            return "Error: Database connection string is not configured."
            
        # Basic SQL injection protection: only allow SELECT queries
        if not query.strip().upper().startswith("SELECT"):
            return "SecurityException: Only SELECT queries are allowed."
            
        try:
            engine = create_engine(self.connection_string)
            with engine.connect() as connection:
                result = connection.execute(text(query))
                rows = result.fetchmany(50) # Limit to 50 rows to prevent memory explosion
                
                output = [str(dict(row._mapping)) for row in rows]
                return "\n".join(output) if output else "Query executed successfully. 0 rows returned."
        except SQLAlchemyError as e:
            return f"Database error: {str(e)}"

class SQLAlchemyDatabaseToolFactory(ToolFactoryBase):
    def create_tool(self) -> BaseTool:
        tool = SQLAlchemyDatabaseTool()
        tool.connection_string = self.config.get("connection_string", "")
        return tool
