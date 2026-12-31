import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import company_snapshot as cs
import pm_view
import public_contract as pc

SUMMARY = ("Acme Robotics, Inc., together with its subsidiaries, designs warehouse robots in the United States, "
           "Germany, Japan, and internationally. It operates through Robots and Software segments. "
           + "The company also offers maintenance services for large distribution centers. " * 6
           + "Acme Robotics, Inc. was founded in 2001 and is headquartered in Boston, Massachusetts.")
META = {"company_name": "Acme Robotics, Inc.", "long_business_summary": SUMMARY, "quote_type": "equity",
        "revenue_growth": 0.25, "forward_pe": 30.0, "debt_to_equity": 12.0}
BLOCK = {"what_it_does": "Acme sells warehouse robots and fleet software subscriptions to retailers.",
         "moat": "High switching costs once its fleet software runs a warehouse.",
         "competitors": ["Globex", "Initech", "globex", "ACME"],
         "competition": "Globex competes hardest on price in Europe."}


def dossier(**extra):
    return {"dossier": "Memo", "technical_narrative": "Trend", "pm_narrative": "Business view.",
            "bullets": {"thesis": "Thesis", "valuation": "Valuation", "timing_watchpoint": "No confirmed catalyst",
                        "drivers": ["One driver", "Two driver", "Three driver"],
                        "risks": ["One risk", "Two risk", "Three risk"]},
            "quality": {"tier": "B", "rationale": "Solid business."},
            "tactical_call": {"action": "WATCH", "reasoning": "Wait"}, **extra}


def report(days=0, **extra):
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return {"meta": dict(META), "_worker_generated_at": stamp,
            "dossier": dossier(_source="claude · fast refresh", **extra)}


def message(payload, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(text=json.dumps(payload))])


def generate(first, second=None, ticker="ACME", meta=META, name="Acme Robotics, Inc."):
    with patch("anthropic.Anthropic"), patch.object(pm_view, "_messages_create_fast", return_value=first) as create, \
            patch.object(pm_view, "_messages_create", return_value=second) as repair, \
            patch.object(pm_view, "_call_with_timeout", side_effect=lambda fn, *a: fn()):
        result = pm_view.get_decision_dossier(ticker, {"action": "watch"}, [], meta, {}, api_key="test",
                                              company_name=name, fast=True)
    return result, create, repair


def test_description_keeps_leading_sentences_and_handles_abbreviations():
    assert cs.short_description(SUMMARY).startswith(
        "Acme Robotics, Inc. designs warehouse robots. It operates through Robots and Software segments.")
    assert len(cs.short_description(SUMMARY)) <= cs.DESCRIPTION_LIMIT
    assert cs.sentences("It sells in the U.S. and grew 4.5% vs. peers. Next one.") == [
        "It sells in the U.S. and grew 4.5% vs. peers.", "Next one."]


def test_provider_description_is_restated_plainly():
    assert cs.plain_description(SUMMARY, "Acme Robotics, Inc.") == (
        "Acme Robotics designs warehouse robots. Its businesses include Robots and Software.")
    assert cs.plain_description(
        "Acme Corp. engages in the development, marketing, and sale of data-driven networking solutions for "
        "data center and campus environments in the Americas, Europe, and the Asia-Pacific. Its networking "
        "solutions consist of Acme OS, a publish-subscribe state-sharing networking operating system offered in "
        "combination with a set of network applications.") == (
        "Acme develops and sells networking solutions for data center and campus networks. "
        "It offers Acme OS, a networking operating system with network applications.")
    assert cs.plain_description("Acme & Company manufactures and distributes various equipment worldwide.") == (
        "Acme makes and sells equipment.")
    assert cs.plain_description("Acme Inc. engages in the processing and sale of timber.") == (
        "Acme processes and sells timber.")
    assert cs.plain_description("Founded by two engineers, the firm builds robots.") == (
        "Founded by two engineers, the firm builds robots.")
    assert cs.plain_description(None) is None


def test_generated_block_is_published_for_current_research():
    snap = pc.research_payload("ACME", report=report(company_snapshot=BLOCK))["company_snapshot"]
    assert snap["what_it_does"] == BLOCK["what_it_does"] and snap["what_it_does_source"] == "research"
    assert snap["moat"] == BLOCK["moat"] and snap["moat_source"] == "research"
    assert snap["competitors"] == ["Globex", "Initech"]
    assert snap["full_description"] == SUMMARY
    assert snap["fundamentals"] == {"revenue_growth": 0.25, "forward_pe": 30.0, "debt_to_equity": 12.0}
    assert snap["research_status"] == "ready"
    assert "key_driver" not in cs.generated_block({**BLOCK, "key_driver": "More subscriptions."})


def test_stale_research_keeps_only_provider_facts():
    snap = pc.research_payload("ACME", report=report(days=9, company_snapshot=BLOCK))["company_snapshot"]
    assert snap["research_status"] == "stale" and snap["what_it_does_source"] == "provider"
    assert snap["moat"] is None and snap["competitors"] == []


def test_missing_research_uses_market_profile_and_leaves_moat_empty():
    snap = pc.research_payload("ACME", market={"security_profile": META})["company_snapshot"]
    assert snap["research_status"] == "unavailable" and snap["what_it_does"]
    assert snap["moat"] is None and snap["competition"] is None and snap["competitors"] == []
    empty = pc.research_payload("ACME")["company_snapshot"]
    assert empty["what_it_does"] is None and empty["fundamentals"] == {}


def test_rules_fallback_never_feeds_the_snapshot():
    snap = pc.research_payload("ACME", report={"meta": META, "_worker_generated_at": datetime.now(timezone.utc).isoformat(),
        "pm": {"thesis": "Fallback", "drivers": ["Wide moat from scale"], "_source": "rules fallback"}})["company_snapshot"]
    assert snap["moat"] is None


def test_older_reports_supply_verbatim_excerpts_only():
    snap = cs.build("ACME", facts=META, allowed=True, research={
        "status": "ready", "quality": {"rationale": "Acme has a durable moat from switching costs, but valuation is high."},
        "drivers": ["Software subscriptions are expanding quickly across existing warehouse customers; more detail"],
        "risks": ["Competition from Globex and Initech: both rivals are cutting robot prices in Europe.",
                  "Retailers may delay automation projects when consumer spending slows sharply."]})
    assert snap["moat"] == "Acme has a durable moat from switching costs." and snap["moat_source"] == "research_excerpt"
    assert snap["competition"].startswith("Competition from Globex and Initech") and snap["competitors"] == []
    assert "key_driver" not in snap and "key_risk" not in snap


def test_moat_excerpt_prefers_an_explanation():
    own = cs._own_tokens("ACME", "Acme Robotics, Inc.")
    claim = "Acme is a high-quality compounder with secular tailwinds, a defensible moat, and strong earnings growth."
    reason = ("Software stack and fleet tools: Acme's proprietary fleet software and custom sensors reduce "
              "commoditization risk vs. low-end robot vendors.")
    assert cs.moat_excerpt([claim, reason], own) == (
        "Acme's proprietary fleet software and custom sensors reduce commoditization risk vs. low-end robot vendors.")
    cause = "Acme leads warehouse automation, with its fleet tools creating durable lock-in for retailers."
    assert cs.moat_excerpt([claim, cause], own) == cause
    assert cs.moat_excerpt([claim], own) == claim
    assert cs.moat_excerpt(["Acme sells proprietary fleet software to retailers."], own) is None
    assert cs.moat_excerpt(["Globex's proprietary software reduces commoditization risk."], own) is None
    assert cs.moat_excerpt(["Proprietary software could create durable lock-in."], own) is None


def test_rival_moats_generic_competition_and_chart_talk_are_not_excerpts():
    snap = cs.build("ACME", facts=META, allowed=True, research={
        "status": "ready", "quality": {"rationale": "Globex's software moat is dominant. RSI at 70 with a moat."},
        "drivers": ["Breakout above the 50-day MA"],
        "risks": ["Rising competition could pressure margins.", "Competition intensifies over time."]})
    assert snap["moat"] is None and snap["competition"] is None


def test_funds_and_crypto_have_no_moat_or_competitors():
    for quote, kind in (("etf", "fund"), ("cryptocurrency", "crypto")):
        snap = cs.build("XYZ", facts={**META, "quote_type": quote}, research={"status": "ready"},
                        generated=BLOCK, allowed=True)
        assert snap["kind"] == kind and snap["moat"] is None and snap["competitors"] == []
    assert snap["fundamentals"] == {}


def test_generated_fields_reject_placeholders_and_chart_language():
    assert cs.generated_block({"moat": "N/A", "what_it_does": "max 30 words: what it sells",
                               "competition": "Price is below the 200-day MA", "competitors": "Globex"}) == {}
    assert cs.generated_block({"moat": "High barriers to entry from licensed spectrum."})["moat"]


def test_snapshot_rides_in_the_same_call():
    result, create, repair = generate(message(dossier(company_snapshot=BLOCK)))
    assert create.call_count == 1 and repair.call_count == 0
    prompt = create.call_args.kwargs["messages"][0]["content"]
    schema = prompt[prompt.index("JSON shape:") + 11:prompt.index("Be specific.")]
    assert "company_snapshot" in json.loads(schema)
    assert "designs warehouse robots" in prompt
    assert result["company_snapshot"]["competitors"] == ["Globex", "Initech"]


def test_missing_or_malformed_snapshot_never_fails_the_report():
    for extra in ({}, {"company_snapshot": "oops"}):
        result, create, repair = generate(message(dossier(**extra)))
        assert result["_source"] == "claude · fast refresh" and "company_snapshot" not in result
        assert repair.call_count == 0


def test_truncated_reply_is_repaired_without_the_snapshot():
    result, _, repair = generate(message({}, "max_tokens"), message(dossier()))
    assert result["_source"] == "claude · fast refresh"
    assert '"company_snapshot"' not in repair.call_args.kwargs["messages"][0]["content"]


def test_identity_guard_drops_only_the_snapshot():
    result, _, _ = generate(message(dossier(company_snapshot={"moat": "Rocket Mortgage scale"})), ticker="RKLB")
    assert result["_source"] == "claude · fast refresh" and "company_snapshot" not in result


def test_snapshot_generation_can_be_disabled_and_needs_identity():
    with patch.dict("os.environ", {"RESEARCH_COMPANY_SNAPSHOT": "0"}):
        _, create, _ = generate(message(dossier()))
    assert "company_snapshot" not in create.call_args.kwargs["messages"][0]["content"]
    _, create, _ = generate(message(dossier()), meta={}, name="ACME")
    assert "company_snapshot" not in create.call_args.kwargs["messages"][0]["content"]


def test_api_image_includes_module():
    assert "company_snapshot.py" in (Path(cs.__file__).parent / "Dockerfile.api").read_text()


def test_foreign_named_subject_is_not_the_requested_company_moat():
    own=cs._own_tokens('ACME','Acme Robotics, Inc.')
    for text in ('Microsoft has a durable moat from high switching costs.',
                 'Google enjoys strong network effects because users attract advertisers.',
                 'Microsoft Azure also has a durable software moat.'):
        assert cs.moat_excerpt([text],own) is None
        assert not cs.generated_block({'moat':text},('ACME','Acme Robotics, Inc.')).get('moat')
    for text in ('Visa and Mastercard enjoy strong network effects.', 'Shopify and Wix enjoy high switching costs.'):
        assert cs.moat_excerpt([text],own) is None
        assert not cs.generated_block({'moat':text},('ACME','Acme Robotics, Inc.')).get('moat')
    assert cs.moat_excerpt(['Acme has a durable moat from high switching costs.'],own)
    assert cs.moat_excerpt(['Acme and its partners have high switching costs.'],own)


def test_plain_description_does_not_strengthen_or_narrow_provider_facts():
    text='Acme Robotics, Inc. supplies products of various sizes.'
    out=cs.plain_description(text,'Acme Robotics, Inc.')
    assert 'various sizes' in out and 'any size' not in out
    text='Acme Robotics, Inc. provides cybersecurity solutions to businesses.'
    out=cs.plain_description(text,'Acme Robotics, Inc.')
    assert 'cybersecurity solutions' in out and 'software' not in out


def test_current_provider_facts_win_over_older_report_metadata():
    saved=report(days=9,company_snapshot=BLOCK)
    saved['meta']['revenue_growth']=0.01
    result=pc.research_payload('ACME',report=saved,market={'security_profile':{**META,'revenue_growth':0.4}})
    snap=result['company_snapshot']
    assert snap['fundamentals']['revenue_growth']==0.4
    assert snap['moat'] is None and snap['competitors']==[]


def test_unmarked_legacy_report_growth_units_are_not_guessed():
    old=report();old.pop('_worker_generated_at');old['meta'].update(revenue_growth=25,earnings_growth=30)
    result=pc.research_payload('ACME',report=old)['company_snapshot']['fundamentals']
    assert 'revenue_growth' not in result and 'earnings_growth' not in result
    result=pc.research_payload('ACME',report=old,market={'security_profile':{'revenue_growth':0.25,'earnings_growth':0.3}})['company_snapshot']['fundamentals']
    assert result['revenue_growth']==0.25 and result['earnings_growth']==0.3


def test_foreign_owner_lists_include_oxford_commas_and_ampersands():
    own=cs._own_tokens('ACME','Acme Robotics')
    for text in ('Visa, Mastercard, and American Express enjoy strong network effects.',
                 'Shopify & Wix have high switching costs.'):
        assert cs.moat_excerpt([text],own) is None
        assert not cs.generated_block({'moat':text},('ACME','Acme Robotics')).get('moat')
    assert cs.moat_excerpt(['Acme Robotics has high switching costs.'],own)
