"""Module 4: Secure Execution Environment & Output-Based Productivity Management.

* :mod:`.workspace`: one hardened Docker workspace per workload, tiered by data class.
* :mod:`.interceptors`: read-only Slack, Gmail and Jira readers that queue tasks.
* :mod:`.review_gate`: calibrated, risk-controlled routing of drafts for review.
* :mod:`.presence`: presence derived only from real calendar blocks and real activity.
* :mod:`.metrics`: per-engagement output metrics (acceptance and edit rates).
* :mod:`.approvals`: recording human decisions and sweeping stale approvals.
* :mod:`.jobs`: the Celery work loop.

Nothing here skips human approval: "ready" only ever means "queued as ready for review".
"""
