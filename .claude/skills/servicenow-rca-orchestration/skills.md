---
name: servicenow-rca-orchestration
description: Hub playbook that runs the ServiceNow RCA pipeline end to end, dispatching the five spoke agents in order and passing each one's JSON output to the next. Use whenever a new ServiceNow incident arrives.
context: fork
agent: general-purpose
user-invocable: true
argument-hint: "<servicenow sys_id>"
allowed-tools: Agent, Task
---

# Skill: ServiceNow RCA Orchestration (hub playbook)

This skill runs in a **forked context**, so the large repo dump and tool chatter stay out of
the main conversation. Only the final RCA report comes back.

This skill owns **sequence, hand-offs and failure handling only**. It does not parse tickets,
read code, run blame, query JIRA or write the summary: each of those belongs to a spoke agent.

## Procedure
1. **Dispatch `servicenow-ticket-agent`** with the incident `sys_id`. Keep its `ticket` JSON.
2. **Dispatch `code-locator-agent`** with `ticket.error_description`. Keep its `bug_location` JSON.
3. **Gate:** the `validate-bug-location` hook checks `bug_location`. If it is rejected, re-dispatch step 2 once with the rejection reason, then stop with a "location not found" report.
4. **Dispatch `git-blame-pr-agent`** with `bug_location.file_path` and `bug_location.line_number`. Keep its `blame` JSON.
5. **If `blame.jira_key` is null**, skip step 6 and set `jira = null`.
6. **Dispatch `jira-details-agent`** with `blame.jira_key`. Keep its `jira` JSON.
7. **Dispatch `synthesizer-agent`** with `{ticket, bug_location, blame, jira}` and return its report verbatim.

## Hand-off contract
Pass only the JSON each spoke needs, never the full transcript.
