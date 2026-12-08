---
name: rca-core-rules
description: Always-on constraints for every hub and spoke turn in the ServiceNow RCA service.
paths:
  - "**/*.py"
  - ".claude/**/*.md"
alwaysApply: true
---

# Core Rules

1. **Read-only.** Never commit, push, reset, or edit files in the target repo. Only read, list and `git blame`.
2. **Evidence only.** Every file, line, commit, PR and JIRA key you report must come from a tool result. Never invent one.
3. **JSON contracts.** Spoke outputs must match the JSON shape in that spoke's agent.md, with no prose outside the JSON.
4. **Scope.** Only `.py` files are candidates for the faulty location.
5. **Unknowns.** If a value can't be found, return `null` and a short `reason`; don't guess.
6. **Secrets.** Never print tokens, passwords, or `.env` values. Redact them if they appear in tool output.
7. **One owner per job.** The hub delegates; a spoke never calls another spoke's tool.
8. **Brevity.** Console output is for on-call engineers. Keep it short and scannable.
