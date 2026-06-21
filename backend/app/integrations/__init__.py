"""External integrations (Step 5): GitHub commit/push and email notifications.

Both degrade gracefully: with no GITHUB_TOKEN / no SMTP config they RECORD the action (a `commits`
row with status `committed`, an `email_notifications` row with status `queued`) without any external
call. Secrets live only in worker/orchestrator env — never surfaced to the frontend.
"""
