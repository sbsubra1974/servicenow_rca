# Remote HTTP (streamable-http) JIRA MCP server exposing the fetch_jira_details tool.
import json
import os
from typing import Annotated

import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import Field

# JIRA connection settings come from environment variables.
JIRA_BASE_URL = os.getenv("JIRA_BASE_URL", "")
JIRA_EMAIL = os.getenv("JIRA_EMAIL", "")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN", "")

# Server listens on http://127.0.0.1:8001/mcp.
mcp = FastMCP("JiraMCP", host="127.0.0.1", port=8001, log_level="ERROR")

# JSON input_schema that the SDK generates from the typed, Field-annotated parameter below.
INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ticket_key": {
            "type": "string",
            "pattern": "^[A-Z][A-Z0-9]+-\\d+$",
            "description": "JIRA issue key, e.g. PAY-123",
        }
    },
    "required": ["ticket_key"],
}


# The decorator registers name + description; FastMCP builds input_schema (INPUT_SCHEMA above) from the signature.
@mcp.tool(
    name="fetch_jira_details",
    description="Fetch a JIRA ticket's summary, status, assignee, type and description by its issue key (e.g. PAY-123).",
)
def fetch_jira_details(
    ticket_key: Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9]+-\d+$", description="JIRA issue key, e.g. PAY-123")],
) -> str:
    # Return labelled demo data when no JIRA instance is configured.
    if not JIRA_BASE_URL:
        return json.dumps({"key": ticket_key, "summary": "Demo: normalise totals before export", "status": "Done",
                           "assignee": "demo.user", "issue_type": "Story", "description": "Demo data - set JIRA_BASE_URL for real tickets.",
                           "url": f"https://example.atlassian.net/browse/{ticket_key}"})
    # Call the JIRA Cloud REST API with basic auth (email + API token).
    resp = httpx.get(f"{JIRA_BASE_URL}/rest/api/3/issue/{ticket_key}", auth=(JIRA_EMAIL, JIRA_API_TOKEN), timeout=20)
    # Report a clear error instead of raising when the ticket is missing or access fails.
    if resp.status_code != 200:
        return json.dumps({"key": ticket_key, "error": f"JIRA returned HTTP {resp.status_code}"})
    # Keep only the fields the RCA needs.
    f = resp.json()["fields"]
    return json.dumps({
        "key": ticket_key,
        "summary": f.get("summary"),
        "status": (f.get("status") or {}).get("name"),
        "assignee": (f.get("assignee") or {}).get("displayName"),
        "issue_type": (f.get("issuetype") or {}).get("name"),
        "description": json.dumps(f.get("description"))[:2000],
        "url": f"{JIRA_BASE_URL}/browse/{ticket_key}",
    })


# Start the server over HTTP so remote MCP clients can connect.
if __name__ == "__main__":
    mcp.run(transport="streamable-http")
