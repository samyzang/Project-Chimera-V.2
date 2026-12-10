"""Facts Chimera's code depends on, with the value the code holds today.

The fact-watch topic hands this list to a research agent, which checks each one
against primary sources and reports any difference as a ``fact_change``
finding. Values are read from the code, so the brief never goes stale.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from chimera.acquisition.thresholds import (
    MICRO_PURCHASE_THRESHOLD,
    SIMPLIFIED_ACQUISITION_THRESHOLD,
    VALID_UNTIL,
)
from chimera.core.config import PROJECT_ROOT
from chimera.entities.states import STATE_RULES

SBA_TABLE = PROJECT_ROOT / "src/chimera/acquisition/data/sba_size_standards.json"


@dataclass(frozen=True)
class WatchedFact:
    id: str
    description: str
    location: str
    current_value: str
    primary_sources: tuple[str, ...]


def _sba_value() -> str:
    try:
        data = json.loads(SBA_TABLE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "table file unreadable"
    return (
        f"effective {data.get('effective')}, last verified current on "
        f"{data.get('verified_current_on')}"
    )


def watched_facts() -> list[WatchedFact]:
    mpt = MICRO_PURCHASE_THRESHOLD[0]
    sat = SIMPLIFIED_ACQUISITION_THRESHOLD[0]
    facts = [
        WatchedFact(
            "far_mpt",
            "FAR 2.101 micro-purchase threshold",
            "src/chimera/acquisition/thresholds.py",
            f"${mpt.amount} effective {mpt.effective}; table valid until {VALID_UNTIL}",
            ("https://www.acquisition.gov/far/2.101", "https://www.federalregister.gov"),
        ),
        WatchedFact(
            "far_sat",
            "FAR 2.101 simplified acquisition threshold",
            "src/chimera/acquisition/thresholds.py",
            f"${sat.amount} effective {sat.effective}",
            ("https://www.acquisition.gov/far/2.101", "https://www.federalregister.gov"),
        ),
        WatchedFact(
            "sba_size_table",
            "SBA Table of Small Business Size Standards (13 CFR 121.201)",
            "src/chimera/acquisition/data/sba_size_standards.json",
            _sba_value(),
            ("https://www.sba.gov/document/support-table-size-standards", "https://www.ecfr.gov"),
        ),
        WatchedFact(
            "fincen_boi",
            "FinCEN beneficial ownership information (BOI) reporting status for US companies",
            "research_notes/.../entities_and_formation.md s.4; src/chimera/entities/",
            "US-formed entities exempt (final rule of 14 Aug 2026); Chimera orders no BOI filing",
            ("https://www.fincen.gov/boi",),
        ),
        WatchedFact(
            "sam_entity_api",
            "SAM.gov Entity Management and Get Opportunities API fields and versions",
            "src/chimera/acquisition/sources/, src/chimera/acquisition/compliance.py",
            "opportunities v2 search; entity registration fields used by the GovCon gate",
            (
                "https://open.gsa.gov/api/get-opportunities-public-api/",
                "https://open.gsa.gov/api/entity-api/",
            ),
        ),
        WatchedFact(
            "sam_notarized_letter",
            "SAM.gov notarized entity administrator letter requirement",
            "src/chimera/entities/human_steps.py, CHIMERA_ENTITIES_SAM_LEAD_TIME_DAYS",
            "a new entity's SAM registration may need a notarized letter; 30-day lead time",
            ("https://www.fsd.gov", "https://sam.gov"),
        ),
        WatchedFact(
            "mercury_api",
            "Mercury banking API: endpoints, auth and recipient scopes",
            "src/chimera/treasury/providers.py",
            "api/v1, bearer token per entity, no recipient-write scope used",
            ("https://docs.mercury.com",),
        ),
        WatchedFact(
            "corpnet_api",
            "CorpNet Business Formation API v2",
            "src/chimera/entities/providers.py",
            "business-formation-v2 package and order endpoints",
            ("https://apidocs.corpnet.com/docs/overview",),
        ),
        WatchedFact(
            "nacha_rules",
            "Nacha operating rules for non-consumer ACH originators (fraud monitoring phases, "
            "Same Day ACH limit)",
            "src/chimera/treasury/",
            "Phase 2 fraud monitoring effective 2026-06-19; Same Day ACH $1M per payment",
            ("https://www.nacha.org/newrules",),
        ),
    ]
    for code, rule in sorted(STATE_RULES.items()):
        filings = "; ".join(f.description for f in rule.filings) or "no filings recorded"
        facts.append(
            WatchedFact(
                f"state_{code.lower()}",
                f"{code} LLC formation fee, annual report and franchise tax",
                "src/chimera/entities/states.py",
                f"formation fee {rule.formation_fee}, annual state cost {rule.annual_state_cost}; "
                f"{filings}",
                ("the state's Secretary of State or tax agency site",),
            )
        )
    return facts
