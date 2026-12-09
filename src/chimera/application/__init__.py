"""Module 2: Compliant Application Accelerator & Identity Localization.

* :mod:`~chimera.application.vault`: verified professional history.
* :mod:`~chimera.application.drafter`: grounded resume and cover letter, refusing
  ungrounded claims and any denial of outside work; ``ApplicationLog`` lifecycle.
* :mod:`~chimera.application.formats`: US resume, UK CV and Europass layouts,
  rendered to Markdown and ``.docx``.
* :mod:`~chimera.application.form_filler`: headed, user-triggered contact-field
  filling that never clicks submit and stops at any CAPTCHA.
* :mod:`~chimera.application.capability` and :mod:`~chimera.application.sf1449`:
  GovCon capability statement, and SF-1449 quote drafting and validation.

Every submission is made by the user; only
:func:`~chimera.application.drafter.mark_submitted_by_user` records one.
"""
