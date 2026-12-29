from datetime import datetime, timezone

import public_contract
import worker

PROFILE = {"market_cap": 100, "forward_pe": 20, "peg": 2,
           "debt_to_equity": 30, "earnings_growth": .1, "revenue_growth": .2}


def research(current):
    report = {
        "pm": {"thesis": "A specific business thesis.", "drivers": ["Driver one"],
               "risks": ["Risk one"], "valuation": "Valuation context."},
        "dossier": {"pm_narrative": "The company sells workflow software to enterprises."},
        "_worker_generated_at": datetime.now(timezone.utc).isoformat(),
        "_fundamentals_fingerprint": worker._fundamentals_fingerprint(PROFILE),
    }
    return public_contract.research_payload("DEMO", report=report, market={"security_profile": current})


def test_unchanged_fundamentals_keep_research_ready():
    result = research(dict(PROFILE, market_cap=110, forward_pe=22))
    assert result["stale_reasons"] == []
    assert result["status"] == "ready"


def test_changed_fundamentals_still_mark_research_stale():
    result = research(dict(PROFILE, revenue_growth=.3))
    assert result["status"] == "stale"
