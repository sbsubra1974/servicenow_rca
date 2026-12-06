# ServiceNow -> GitHub -> git blame -> JIRA MCP RCA webhook, built with the Claude Agent SDK (hub and spoke).
import asyncio
import json
import os
import re
import subprocess
import threading
from pathlib import Path

from claude_agent_sdk import (
    AgentDefinition, AssistantMessage, ClaudeAgentOptions, HookMatcher, ResultMessage, ToolUseBlock,
    create_sdk_mcp_server, query, tool,
)
from flask import Flask, jsonify, request
from github import Github

# Configuration comes from environment variables.
REPO_NAME = os.getenv("GITHUB_REPO", "your-org/your-repo")
REPO_LOCAL_PATH = os.getenv("REPO_LOCAL_PATH", "./repo_clone")
JIRA_MCP_URL = os.getenv("JIRA_MCP_URL", "http://127.0.0.1:8001/mcp")
WEBHOOK_SECRET = os.getenv("SERVICENOW_WEBHOOK_SECRET", "")
MODEL = "claude-opus-5-5"
BASE_DIR = Path(__file__).parent
CLAUDE_DIR = BASE_DIR / ".claude"
JIRA_KEY_RE = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b")

# Flask app, GitHub client and an in-memory store of received tickets.
app = Flask(__name__)
github = Github(os.getenv("GITHUB_TOKEN"))
TICKETS: dict[str, dict] = {}


def read_md(path: Path) -> tuple[dict, str]:
    # Split a markdown file into simple key: value front matter and body.
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}, text
    _, front, body = text.split("---", 2)
    meta = dict(line.split(":", 1) for line in front.splitlines() if ":" in line and not line.startswith(" "))
    return {k.strip(): v.strip().strip('"') for k, v in meta.items()}, body.strip()


def load_agents() -> dict[str, AgentDefinition]:
    # Build one subagent (spoke) per .claude/agent/<name>/agent.md file.
    agents = {}
    for md in sorted(CLAUDE_DIR.glob("agent/*/agent.md")):
        meta, body = read_md(md)
        tools = [t.strip() for t in meta.get("tools", "").split(",") if t.strip()]
        agents[meta["name"]] = AgentDefinition(description=meta["description"], prompt=body, tools=tools, model=meta.get("model", "inherit"))
    return agents


# Hub system prompt stack: claude.md + rules.md + skill playbook.
HUB_SYSTEM = "\n\n".join(read_md(CLAUDE_DIR / p)[1] for p in ["claude/claude.md", "rules/rules.md", "skills/servicenow-rca-orchestration/skills.md"])


def as_text(data) -> dict:
    # Wrap a value in the MCP tool-result shape the Agent SDK expects.
    return {"content": [{"type": "text", "text": data if isinstance(data, str) else json.dumps(data)}]}


@tool("fetch_servicenow_ticket", "Return the ServiceNow incident delivered by the business-rule webhook.", {"sys_id": str})
async def fetch_servicenow_ticket(args):
    # Spoke 1 tool: hand back the stored webhook payload.
    return as_text(TICKETS.get(args["sys_id"], {"error": "unknown sys_id"}))


@tool("fetch_repo_files", "Return every .py file in the GitHub repo with numbered lines.", {})
async def fetch_repo_files(args):
    # Spoke 2 tool: walk the repo via the GitHub client and number each line.
    repo, stack, dump = github.get_repo(REPO_NAME), [""], []
    while stack:
        for item in repo.get_contents(stack.pop()):
            if item.type == "dir":
                stack.append(item.path)
            elif item.name.endswith(".py"):
                lines = item.decoded_content.decode("utf-8", "replace").splitlines()
                dump.append(f"--- FILE: {item.path} ---\n" + "\n".join(f"{i}: {l}" for i, l in enumerate(lines, 1)))
    return as_text("\n\n".join(dump))


def git(*args: str) -> str:
    # Run a read-only git command in the local clone.
    return subprocess.run(["git", "-C", REPO_LOCAL_PATH, *args], capture_output=True, text=True, check=True).stdout


@tool("git_blame_line", "git blame one line and return its commit, pull request and JIRA key.", {"file_path": str, "line_number": int})
async def git_blame_line(args):
    # Spoke 3 tool: blame the line, then look up the PR and JIRA key.
    if not Path(REPO_LOCAL_PATH).exists():
        subprocess.run(["git", "clone", f"https://github.com/{REPO_NAME}.git", REPO_LOCAL_PATH], check=True)
    n = args["line_number"]
    sha = git("blame", "-L", f"{n},{n}", "--porcelain", args["file_path"]).split()[0]
    author, date, message = git("log", "-1", "--format=%an%x1f%aI%x1f%B", sha).split("\x1f")
    pulls = list(github.get_repo(REPO_NAME).get_commit(sha).get_pulls())
    pr = pulls[0] if pulls else None
    sources = ([pr.title, pr.head.ref] if pr else []) + [message]
    jira = next((m.group() for s in sources if (m := JIRA_KEY_RE.search(s or ""))), None)
    return as_text({"commit_sha": sha[:10], "author": author, "date": date, "commit_message": message.strip(),
                    "pr_number": pr.number if pr else None, "pr_title": pr.title if pr else None,
                    "pr_url": pr.html_url if pr else None, "jira_key": jira})


async def validate_bug_location(input_data, tool_use_id, context):
    # PreToolUse hook (hook.md): deny git blame for a non-.py path or a bad line number.
    args = input_data.get("tool_input", {})
    path, line = args.get("file_path"), args.get("line_number")
    if isinstance(path, str) and path.endswith(".py") and ".." not in path and isinstance(line, int) and line >= 1:
        return {}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": f"Invalid bug_location {path!r}:{line!r}"}}


# In-process MCP server holding the deterministic local tools.
RCA_SERVER = create_sdk_mcp_server(name="rca", version="1.0.0", tools=[fetch_servicenow_ticket, fetch_repo_files, git_blame_line])


def build_options() -> ClaudeAgentOptions:
    # Wire hub prompt, spokes, local + remote MCP servers, hook and tool permissions together.
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=HUB_SYSTEM,
        cwd=str(BASE_DIR),
        agents=load_agents(),
        mcp_servers={"rca": RCA_SERVER, "jira": {"type": "http", "url": JIRA_MCP_URL}},
        allowed_tools=["Agent", "Task", "mcp__rca__fetch_servicenow_ticket", "mcp__rca__fetch_repo_files",
                       "mcp__rca__git_blame_line", "mcp__jira__fetch_jira_details"],
        disallowed_tools=["Bash", "Write", "Edit"],
        hooks={"PreToolUse": [HookMatcher(matcher="mcp__rca__git_blame_line", hooks=[validate_bug_location])]},
    )


async def run_pipeline(sys_id: str) -> None:
    # Hub: let Claude run the orchestration skill and stream progress to the console.
    prompt = f"New ServiceNow incident sys_id={sys_id}. Run the servicenow-rca-orchestration procedure and return the synthesizer report."
    async for msg in query(prompt=prompt, options=build_options()):
        if isinstance(msg, AssistantMessage):
            for block in msg.content:
                if isinstance(block, ToolUseBlock):
                    print(f"  -> {block.name} {json.dumps(block.input)[:120]}")
        elif isinstance(msg, ResultMessage):
            print("\n" + (msg.result or f"RCA ended with no report ({msg.subtype})"))


def run_in_thread(sys_id: str) -> None:
    # Run the async pipeline on its own event loop and report failures.
    try:
        asyncio.run(run_pipeline(sys_id))
    except Exception as exc:
        print(f"RCA failed for {sys_id}: {exc!r}")


@app.post("/servicenow/webhook")
def servicenow_webhook():
    # Receive the ServiceNow business-rule POST, store it and acknowledge immediately.
    if WEBHOOK_SECRET and request.headers.get("X-Webhook-Secret") != WEBHOOK_SECRET:
        return jsonify({"error": "unauthorized"}), 401
    payload = request.get_json(force=True)
    sys_id = payload.get("sys_id") or payload.get("number")
    TICKETS[sys_id] = payload
    print(f"\n=== Incident {payload.get('number')} received ===")
    threading.Thread(target=run_in_thread, args=(sys_id,), daemon=True).start()
    return jsonify({"status": "accepted", "incident": payload.get("number")}), 202


# Start the Flask webhook server.
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001)
