"""Module 7: the Advisor.

Research agents watch the web and GitHub for security advisories, changes to the
facts Chimera's code depends on, new tools and techniques, and the gaps the
research notes leave open. They only read: web search, web fetch and a read-only
GitHub client. Each run stores deduplicated, scrubbed findings and nothing else.

A finding can become a proposal; a human accepts or rejects it, and accepting
yields a Markdown implementation brief. Chimera never changes its own code,
configuration, dependencies, prompts or invariants because of research.

The advisor chat answers questions from an allowlisted set of repository docs
and the stored findings and proposals. It never reads workload data.
"""
