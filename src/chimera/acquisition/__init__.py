"""Module 1: sanctioned sourcing, the GovCon compliance gate and fit scoring.

* ``sources``: SAM.gov API and bulk CSV, Greenhouse/Lever/Ashby public boards,
  USAJOBS and Adzuna, all yielding :class:`~chimera.acquisition.sources.RawOpportunity`.
  Link-out-only sites (LinkedIn, Indeed, Wellfound, Workday) are never fetched.
* ``language``: local detection and translation to English.
* ``govcon_scan`` + ``compliance``: CUI quarantine, AI-clause flags and the
  fail-closed eligibility gate; ``thresholds``: effective-dated FAR thresholds.
* ``scoring``: the fit scorer (``FitScore``) and the legacy ``VolumeScore``.
* ``pipeline`` and ``jobs``: the end-to-end run and its Celery tasks.
"""
