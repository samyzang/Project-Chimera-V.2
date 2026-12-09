"""Module 6a: legal entities, formation and entity compliance.

Chimera keeps an affiliation register of every entity the user owns (formed by
Chimera or not), plans which entity an opportunity should use, prepares filings
and checklists, and tracks compliance deadlines. Every legally operative step
(signing, the EIN application, tax elections, SAM.gov, bank KYC, size and
socio-economic representations) is the human's; Chimera prepares it and records
the human's confirmation.

Public contracts used by other modules:

* :func:`chimera.entities.size.aggregate_size`
* :func:`chimera.entities.standing.entity_in_good_standing`
* :func:`chimera.entities.hooks.queue_entity_plan`
"""
