---
name: rca-testing-rules
description: Rules Claude follows when writing or running tests for the ServiceNow RCA service.
paths:
  - "tests/**/*.py"
  - "**/test_*.py"
alwaysApply: false
---

# Testing Rules

1. Use `pytest`. Put tests in `tests/`, one file per module (`test_app_anthropic_sdk.py`, `test_mcp_server.py`, ...).
2. **No live calls.** Mock GitHub (`github.Github`), Anthropic (`anthropic.Anthropic`), `subprocess.run` (git blame) and the MCP `ClientSession`.
3. Use the Flask test client to POST a sample ServiceNow payload, and assert a `202` response.
4. Test the bug-location JSON contract: valid payload passes; a missing `file_path`, `line_number <= 0`, or a non-`.py` file is rejected.
5. Test the JIRA-key regex against commit messages like `PAY-123 fix rounding` and `[OPS-9] hotfix`.
6. Test `fetch_jira_details` with `JIRA_BASE_URL` unset (demo data) and with a mocked HTTP 404.
7. Every new function gets at least one happy-path test and one failure-path test.
