from datetime import datetime, timezone
from itertools import product
from pathlib import Path

import market_briefing_sources as sources
import market_outlook_explanation as explanation
import worker


def snapshot(assets, macro):
    result = worker._streamlit_regime_score(assets=assets, macro=macro)
    return {"assets": assets, "macro": macro, "score": result["score"],
            "reasons": result["drivers"] + result["risks"], "opportunity_label": result["window"],
            "entry_timing": result["timing"], "data_trust": {"executable": True}}


LIVE_ASSETS = {"SPY": {"last": 732.35, "vs_20d_pct": 1.518, "vs_50d_pct": -0.3213,
                       "return_5d_pct": 0.5009, "return_20d_pct": -0.5835},
               "^VIX": {"last": 15.96, "peak_5d": 15.96, "drop_from_5d_peak_pct": 0.0}}
LIVE_MACRO = {"ism": 55.4, "fear_greed": 10, "hy_oas_bps": 351.0, "yield_curve_bps": 22.0}


def test_explanation_reconciles_with_every_engine_branch():
    trends = [(4, 5), (1, 2), (-1, 2), (1, -2), (-1, -2)]
    moves = [(1, 6), (-1, 0)]
    vixes = [(15, 16, 5), (28, 29, 3), (40, 41, 2), (22, 30, 36), (36, 45, 25)]
    seen = set()
    for (d20, d50), (r5, r20), (vix, peak, drop), hy, fg, (ism, curve) in product(
            trends, moves, vixes, (300, 375, 420, 500), (None, 10, 30, 50, 80),
            ((48, -10), (52, -10), (52, 20))):
        assets = {"SPY": {"last": 500, "vs_20d_pct": d20, "vs_50d_pct": d50,
                          "return_5d_pct": r5, "return_20d_pct": r20},
                  "^VIX": {"last": vix, "peak_5d": peak, "drop_from_5d_peak_pct": drop}}
        macro = {"hy_oas_bps": hy, "fear_greed": fg, "ism": ism, "yield_curve_bps": curve}
        saved = snapshot(assets, macro)
        result = explanation.for_snapshot(saved)
        assert result is not None, saved
        assert result["score_min"] <= result["score"] <= result["score_max"]
        seen.update(saved["reasons"])
    assert len(seen) == 14


def test_explanation_names_points_timing_and_next_levels():
    result = explanation.for_snapshot(snapshot(LIVE_ASSETS, LIVE_MACRO))
    points = {row["key"]: row["points"] for row in result["components"]}
    assert points == {"trend": -1, "credit": 0, "volatility": 0, "sentiment": 1, "economy": 0}
    assert result["timing"]["affects_outlook"] is False
    assert "crypto Fear & Greed is 10" in result["timing"]["reason"]
    texts = " ".join(row["text"] for row in result["score_changes"])
    assert "above $734.71 (50-day average)" in texts
    assert "narrow below 350 bps" in texts and "rises above 25" in texts


def test_unreconciled_or_blocked_snapshots_get_no_explanation():
    saved = snapshot(LIVE_ASSETS, LIVE_MACRO)
    for change in ({"score": 2}, {"reasons": ["other"]}, {"entry_timing": "Wait"},
                   {"data_trust": {"executable": False}}, {"assets": {}}, {"assets": "bad"}):
        assert explanation.for_snapshot({**saved, **change}) is None


def test_api_serves_explanation_without_changing_saved_snapshot(monkeypatch):
    import api_repository
    saved = snapshot(LIVE_ASSETS, LIVE_MACRO)
    monkeypatch.setattr(api_repository.backend_layer, "read_json_table", lambda *a, **k: {"day": saved})
    monkeypatch.setattr(api_repository.macro_reconciliation, "for_snapshot", lambda s: {})
    served = api_repository.regime()["regime"]
    assert served["score_explanation"]["score"] == saved["score"] == served["score"]
    assert "score_explanation" not in saved
    assert "market_outlook_explanation.py" in (Path(__file__).parents[1] / "Dockerfile.api").read_text()


ICS = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:GDP (Advance Estimate)\\, 4th Quarter\n"
       "DTSTART;VALUE=DATE-TIME:20270105T133000Z\nEND:VEVENT\nEND:VCALENDAR")
YEAR_END = datetime(2026, 12, 30, 15, tzinfo=timezone.utc)


def test_bea_feed_covers_year_end_gap(monkeypatch):
    html = ('<table id="release-schedule-table"><tr><th>Year 2026</th></tr>'
            '<tr><td>December 23 8:30 AM</td><td>News</td><td>GDP</td></tr></table>')
    for page in ("<p>See the 2027 schedule</p>", html, None):
        def download(url, page=page):
            if url == sources.BEA_ICS:
                return ICS
            if url == sources.CALENDARS["BEA"] and page is not None:
                return page
            raise OSError("unavailable")
        monkeypatch.setattr(sources, "download", download)
        result = sources.collect(YEAR_END)
        assert result["calendar_coverage"] == {"BEA": "verified", "BLS": "unavailable"}
        assert [(row["source"], row["event"], row["url"]) for row in result["calendar"]] == [
            ("BEA", "GDP (Advance Estimate), 4th Quarter", sources.CALENDARS["BEA"])]


def test_expired_bea_feed_stays_unavailable(monkeypatch):
    monkeypatch.setattr(sources, "download", lambda url: ICS if url == sources.BEA_ICS else "<p>none</p>")
    result = sources.collect(datetime(2027, 3, 1, tzinfo=timezone.utc))
    assert result["calendar_coverage"]["BEA"] == "unavailable"


def test_stored_explanation_is_dropped_when_reconciliation_fails(monkeypatch):
    import api_repository
    saved = snapshot(LIVE_ASSETS, LIVE_MACRO)
    stale = explanation.for_snapshot(saved)
    monkeypatch.setattr(api_repository.macro_reconciliation, "for_snapshot", lambda s: {})
    reused = {**saved, "score": 2, "score_explanation": stale}
    monkeypatch.setattr(api_repository.backend_layer, "read_json_table", lambda *a, **k: {"day": reused})
    assert "score_explanation" not in api_repository.regime()["regime"]
    assert reused["score_explanation"] is stale
    reused.update(score=saved["score"], score_explanation={"version": "old"})
    assert api_repository.regime()["regime"]["score_explanation"] == stale


def test_published_gauge_boundaries_match_engine():
    def signals(**macro):
        return worker._streamlit_regime_score(assets={}, macro=macro)["signals"]
    assert signals(ism=49.9)["t1_ism"] == "WARNING" and signals(ism=50)["t1_ism"] == "CLEAR"
    assert [signals(hy_oas_bps=v)["t3_hy_oas"] for v in (449, 450, 600)] == ["CLEAR", "ELEVATED", "FIRING"]
    assert [signals(yield_curve_bps=v)["yield_curve"] for v in (-1, 0, 50)] == ["INVERTED", "FLAT", "STEEPENING"]
    t2 = lambda now, prev: signals(unemployment=now, unemployment_previous=prev)["t2_unemployment"]
    assert [t2(4.2, 4.1), t2(4.0, 3.9), t2(4.2, 4.3), t2(4.5, 4.5)] == ["FIRING", "APPROACHING", "RETREATING", "CLEAR"]


def test_missing_crypto_sentiment_is_not_called_greed():
    import crypto_regime
    bull = dict(btc_vs_200=10, btc_vs_20=3, drawdown_cycle=-5, return_90=10)
    missing = crypto_regime.assess(**bull, fear_greed=None)["opportunity"]
    assert missing["label"] == "Wait" and "unavailable" in missing["detail"]
    assert "greed" in crypto_regime.assess(**bull, fear_greed=80)["opportunity"]["detail"]


def test_estimated_dominance_is_not_presented_as_live(monkeypatch):
    import api_repository
    import crypto_regime
    crypto = crypto_regime.assess(btc_vs_200=10, btc_vs_20=3, drawdown_cycle=-5, return_90=10,
                                  fear_greed=50, ethbtc_change=8, btc_dominance=55.0)
    crypto["metrics"] = {"btc_dominance_pct": 55.0, "btc_dominance_is_estimate": True}
    saved = {**snapshot(LIVE_ASSETS, LIVE_MACRO), "crypto_regime": crypto}
    monkeypatch.setattr(api_repository.backend_layer, "read_json_table", lambda *a, **k: {"day": saved})
    served = api_repository.regime()["regime"]["crypto_regime"]
    body = next(row["body"] for row in served["narrative"] if row["heading"] == "Positioning")
    assert "fixed placeholder" in body and "55.0%" not in body
    assert "unavailable" in served["positioning"]["detail"]
    assert served["positioning"]["label"] == crypto["positioning"]["label"]
    assert "55.0%" in crypto["narrative"][2]["body"]
    live = {**crypto, "metrics": {"btc_dominance_is_estimate": False}}
    assert explanation.label_estimated_dominance(live) is live
