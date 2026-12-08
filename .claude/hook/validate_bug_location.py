# PreToolUse hook: blocks git blame when the bug location is invalid.
import json
import sys

# Hook input arrives as JSON on stdin.
tool_input = json.load(sys.stdin).get("tool_input", {})
path, line = tool_input.get("file_path"), tool_input.get("line_number")

# Exit code 2 blocks the tool call and sends stderr back to Claude.
if not isinstance(path, str) or not path.endswith(".py") or ".." in path:
    print(f"Rejected file_path {path!r}: must be a repo-relative .py path", file=sys.stderr)
    sys.exit(2)
if not isinstance(line, int) or line < 1:
    print(f"Rejected line_number {line!r}: must be an integer >= 1", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
