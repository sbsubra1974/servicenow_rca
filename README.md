# servicenow_rca
# ServiceNow -> GitHub -> git blame -> JIRA MCP autonomous Claude Code based AI application
Integrating ServiceNow with Claude Code, GitHub Repo, and JIRA:
This repo has resuable custom skills, rules, hooks, resuable mcp server definitions, focusing on memory persistence, and token optimisations
##
Goal: To build an agentic AI application that automatically maps a ServiceNow incident to a faulty line of code, a GitHub Pull Request (PR), and a Jira ticket

The Automated Architecture Workflow

ServiceNow Trigger: A Business Rule triggers a custom webhook when a ticket is created or updated.

Payload Delivery: The webhook sends ticket details (error logs, description, stack trace) to your automation script.

Claude Analysis: The script passes the error context and relevant repository file structures to the Claude API. Claude identifies the exact file and root-cause line of code.

GitHub & Jira Lookup: The script uses the GitHub API to find the last PR modifying that line (git blame) and searches the Jira API using the PR's branch name or commit message.

ServiceNow Update: The script posts the suspected line of code, GitHub PR link, and Jira ID back into the ServiceNow ticket work notes.

Key application-level Components:-

1.	ServiceNow business rule creation (custom webhook events)
2.	Claude code GitHub App
3.	GitHub's GraphQL API
4.	JIRA MCP
5.	GitHub MCP (if it exposes git blame operation)
6.	AI capabilities(AI Core etc), data layers(HANA cloud, Databricks etc), integration layers (GitHub, ServiceNow etc), and runtime services within the SAP ecosystem via AI Golden Path

