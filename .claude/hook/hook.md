---
name: validate-bug-location
description: PreToolUse guardrail that blocks git blame unless the bug_location is a real .py file with a positive line number.
event: PreToolUse
matcher: mcp__rca__git_blame_line
type: command
command: python .claude/hook/validate_bug_location.py
registered_in: .claude/settings.json
---

# Hook: validate-bug-location

**Why:** The code-locator output is model-generated. This deterministic check stops a bad path
or line number from reaching `git blame`.

**When:** Before every `mcp__rca__git_blame_line` call (PreToolUse).

**Checks:**
1. `file_path` is a non-empty string ending in `.py` with no `..` segment.
2. `line_number` is an integer >= 1.

**On failure:** exit code `2` with the reason on stderr, so the call is blocked and the reason
goes back to Claude so it can correct itself.

**Where it runs:**
- Claude Code CLI: `.claude/settings.json` -> `hooks.PreToolUse` -> `validate_bug_location.py`.
- `app_agent_sdk.py`: the same check as a `HookMatcher` Python callback.
- `app_anthropic_sdk.py`: the same check as a plain function before `git blame`.
