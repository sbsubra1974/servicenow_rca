# ServiceNow -> GitHub -> git blame -> JIRA MCP RCA webhook, built with the Anthropic Python SDK.
import asyncio
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import anthropic
from flask import Flask, jsonify, request
from github import Github
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

# Configuration comes from environment variables.
REPO_NAME = os.getenv("GITHUB_REPO", "your-org/your-repo")
REPO_LOCAL_PATH = os.getenv("REPO_LOCAL_PATH", "./repo_clone")
JIRA_MCP_URL = os.getenv("JIRA_MCP_URL", "http://127.0.0.1:8001/mcp")
WEBHOOK_SECRET = os.getenv("SERVICENOW_WEBHOOK_SECRET", "")
MODEL = "claude-opus-5-5"
CLAUDE_DIR = Path(__file__).parent / ".claude"
JIRA_KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")

# Clients for Flask, Claude and GitHub.
app = Flask(__name__)
claude = anthropic.Anthropic()
github = Github(os.getenv("GITHUB_TOKEN"))

# Pre-defined JSON format Claude must return for the bug location (step 4).
BUG_LOCATION_SCHEMA = {
    "type": "object",
    "properties": {
        "file_path": {"type": "string"},
        "line_number": {"type": "integer"},
        "code_line": {"type": "string"},
        "confidence": {"type": "number"},
        "reason": {"type": "string"},
    },
    "required": ["file_path", "line_number", "code_line", "confidence", "reason"],
    "additionalProperties": False,
}


def load_md(rel_path: str) -> str:
    # Return a .claude markdown file's body without its front matter.
    text = (CLAUDE_DIR / rel_path).read_text(encoding="utf-8")
    return text.split("---", 2)[2].strip() if text.startswith("---") else text


# System prompt stack: hub (claude.md) + rules + skill procedure.
HUB_SYSTEM = "\n\n".join(load_md(p) for p in ["claude/claude.md", "rules/rules.md", "skills/servicenow-rca-orchestration/skills.md"])


def ask_claude(system: str, messages: list, **kwargs):
    # Call Claude with server-side refusal fallback enabled and fail loudly on a refusal.
    resp = claude.beta.messages.create(
        model=MODEL, max_tokens=16000, system=system, messages=messages,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs,
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError(f"Claude declined: {resp.stop_details}")
    return resp


def text_of(resp) -> str:
    # Join the text blocks of a Claude response.
    return "".join(b.text for b in resp.content if b.type == "text")


def extract_ticket(payload: dict) -> dict:
    # Step 2: normalise the ServiceNow business-rule payload; the description is the user query.
    return {
        "number": payload.get("number"),
        "sys_id": payload.get("sys_id"),
        "short_description": payload.get("short_description"),
        "priority": payload.get("priority"),
        "error_description": payload.get("description") or payload.get("short_description", ""),
    }


def fetch_repo_files() -> str:
    # Step 3: fetch every .py file from GitHub with line numbers for precise referencing.
    repo, stack, dump = github.get_repo(REPO_NAME), [""], []
    while stack:
        for item in repo.get_contents(stack.pop()):
            if item.type == "dir":
                stack.append(item.path)
            elif item.name.endswith(".py"):
                lines = item.decoded_content.decode("utf-8", "replace").splitlines()
                numbered = "\n".join(f"{i}: {l}" for i, l in enumerate(lines, 1))
                dump.append(f"--- FILE: {item.path} ---\n{numbered}")
    return "\n\n".join(dump)


def locate_bug(error_description: str, codebase: str) -> dict:
    # Step 4: ask Claude (code-locator-agent prompt) for file + line in the pre-defined JSON format.
    resp = ask_claude(
        system=HUB_SYSTEM + "\n\n" + load_md("agent/code-locator-agent/agent.md"),
        messages=[{"role": "user", "content": f"<codebase>\n{codebase}\n</codebase>\n\n<error_description>\n{error_description}\n</error_description>"}],
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": BUG_LOCATION_SCHEMA}},
    )
    return json.loads(text_of(resp))


def validate_bug_location(loc: dict) -> None:
    # Hook (hook.md): reject anything that isn't a real .py path and a positive line number.
    if not str(loc.get("file_path", "")).endswith(".py") or ".." in loc["file_path"]:
        raise ValueError(f"Invalid file_path: {loc.get('file_path')!r}")
    if not isinstance(loc.get("line_number"), int) or loc["line_number"] < 1:
        raise ValueError(f"Invalid line_number: {loc.get('line_number')!r}")


def git(*args: str) -> str:
    # Run a read-only git command in the local clone.
    return subprocess.run(["git", "-C", REPO_LOCAL_PATH, *args], capture_output=True, text=True, check=True).stdout


def git_blame_line(file_path: str, line_number: int) -> dict:
    # Steps 5-6: git blame the line, then find its PR and JIRA key.
    if not Path(REPO_LOCAL_PATH).exists():
        subprocess.run(["git", "clone", f"https://github.com/{REPO_NAME}.git", REPO_LOCAL_PATH], check=True)
    porcelain = git("blame", "-L", f"{line_number},{line_number}", "--porcelain", file_path)
    sha = porcelain.split()[0]
    author, date, message = git("log", "-1", "--format=%an%x1f%aI%x1f%B", sha).split("\x1f")
    pulls = list(github.get_repo(REPO_NAME).get_commit(sha).get_pulls())
    pr = pulls[0] if pulls else None
    # Prefer the JIRA key in the PR title, then the branch name, then the commit message.
    sources = [pr.title, pr.head.ref] if pr else []
    jira = next((m.group() for s in sources + [message] if (m := JIRA_KEY_RE.search(s or ""))), None)
    return {"commit_sha": sha[:10], "author": author, "date": date, "commit_message": message.strip(),
            "pr_number": pr.number if pr else None, "pr_title": pr.title if pr else None,
            "pr_url": pr.html_url if pr else None, "jira_key": jira}


async def fetch_jira_via_mcp(jira_key: str, error_description: str) -> dict:
    # Step 8: open an in-session MCP client to the remote HTTP JIRA MCP server.
    async with streamablehttp_client(JIRA_MCP_URL) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            # Step 8: discover all tools the server offers.
            tools = [{"name": t.name, "description": t.description, "input_schema": t.inputSchema}
                     for t in (await session.list_tools()).tools]
            # Step 9: send tools + user query + JIRA key + jira-details-agent system prompt to Claude.
            messages = [{"role": "user", "content": f"Error: {error_description}\nFetch details for JIRA ticket {jira_key}."}]
            resp = ask_claude(system=load_md("agent/jira-details-agent/agent.md"), messages=messages,
                              tools=tools, tool_choice={"type": "auto"}, output_config={"effort": "low"})
            # Step 10: Claude picks fetch_jira_details in a tool_use block.
            tool_use = next((b for b in resp.content if b.type == "tool_use"), None)
            if tool_use is None:
                return {"key": jira_key, "error": "Claude did not request a JIRA tool"}
            # Step 11: deterministic block that calls the remote tool via the MCP client.
            result = await session.call_tool(tool_use.name, tool_use.input)
            # Step 12: the tool output is the JIRA ticket details.
            return json.loads(result.content[0].text)


def synthesize(context: dict) -> str:
    # Step 13: synthesizer-agent turns all collected JSON into the console report.
    resp = ask_claude(system=load_md("agent/synthesizer-agent/agent.md"),
                      messages=[{"role": "user", "content": json.dumps(context, indent=2)}],
                      output_config={"effort": "medium"})
    return text_of(resp)


def run_pipeline(payload: dict) -> None:
    # Hub: run steps 2-13 in order and print the RCA to the console.
    try:
        ticket = extract_ticket(payload)
        print(f"\n[1/5] Ticket {ticket['number']}: {ticket['short_description']}")
        bug_location = locate_bug(ticket["error_description"], fetch_repo_files())
        validate_bug_location(bug_location)
        print(f"[2/5] Suspect: {bug_location['file_path']}:{bug_location['line_number']}")
        blame = git_blame_line(bug_location["file_path"], bug_location["line_number"])
        print(f"[3/5] Commit {blame['commit_sha']}  PR #{blame['pr_number']}  JIRA {blame['jira_key']}")
        jira = asyncio.run(fetch_jira_via_mcp(blame["jira_key"], ticket["error_description"])) if blame["jira_key"] else None
        print(f"[4/5] JIRA fetched: {bool(jira)}")
        print("[5/5] Synthesizing...\n")
        print(synthesize({"ticket": ticket, "bug_location": bug_location, "blame": blame, "jira": jira}))
    except Exception as exc:
        print(f"RCA failed for {payload.get('number')}: {exc!r}")


@app.post("/servicenow/webhook")
def servicenow_webhook():
    # Step 1: receive the ServiceNow business-rule POST and acknowledge it immediately.
    if WEBHOOK_SECRET and request.headers.get("X-Webhook-Secret") != WEBHOOK_SECRET:
        return jsonify({"error": "unauthorized"}), 401
    payload = request.get_json(force=True)
    threading.Thread(target=run_pipeline, args=(payload,), daemon=True).start()
    return jsonify({"status": "accepted", "incident": payload.get("number")}), 202


# Start the Flask webhook server.
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
