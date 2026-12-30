"""Read-only explanation of a saved Market Outlook score.

`worker._streamlit_regime_score` owns the rules. This module restates them for
readers and is published only when its points, labels and timing exactly match
the saved result, so drift in either copy hides the explanation.
"""
import math
import re

VERSION = "outlook-explanation-1"
SCORE_MIN, SCORE_MAX = -10, 5
BANDS = [
    {"label": "Favorable", "range": "3 or higher"},
    {"label": "Mixed", "range": "0 to 2"},
    {"label": "Unfavorable", "range": "Below 0"},
]
CONTEXT_ONLY = [
    "Unemployment rate", "S&P 500 200-day average", "Nasdaq 100 (QQQ)",
    "Equal-weight S&P 500 (RSP)", "High-yield bond fund (HYG)", "Fed liquidity", "News headlines",
]

GAUGE_RULES = {
    "t1_ism": "Warning below 50.",
    "t2_unemployment": ("Warning at 4.2% or higher and rising from the prior month. Building at 4.0% or higher "
                        "and rising. Easing at 4.2% or higher and falling. Otherwise no warning."),
    "t3_hy_oas": "Elevated at 450 bps or more. Severe stress at 600 bps or more. The score uses lower cutoffs.",
    "yield_curve": "Inverted below 0 bps. Flat from 0 to under 50 bps. Upward sloping at 50 bps or more.",
}


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def _pct(value):
    # Keep enough precision near zero that the sign agrees with the rule.
    digits = 2 if 0 < abs(value) < 0.05 else 1
    if 0 < abs(value) < 0.005:
        digits = 4
    return f"{value:+.{digits}f}%"


def _bps(value):
    return f"{value:,.0f} bps" if abs(value - round(value)) < 0.05 else f"{value:,.1f} bps"


def _vix(value):
    return f"{value:.2f}"


def _row(key, label, points, summary, reading, rule, source=None):
    return {"key": key, "label": label, "points": points, "summary": summary,
            "reading": reading, "rule": rule, "source_reason": source}


def _components(assets, macro):
    spy, vix = assets.get("SPY") or {}, assets.get("^VIX") or {}
    d20, d50 = _num(spy.get("vs_20d_pct")), _num(spy.get("vs_50d_pct"))
    r5, r20 = _num(spy.get("return_5d_pct")), _num(spy.get("return_20d_pct"))
    level, peak, drop = _num(vix.get("last")), _num(vix.get("peak_5d")), _num(vix.get("drop_from_5d_peak_pct"))
    hy, fg = _num(macro.get("hy_oas_bps")), _num(macro.get("fear_greed"))
    ism, curve = _num(macro.get("ism")), _num(macro.get("yield_curve_bps"))
    rows = []

    rule = ("SPY above both its 20-day and 50-day averages: +2 · Above the 50-day only: +1 · "
            "Below both: −2 · Otherwise: −1")
    if d20 is None or d50 is None:
        rows.append(_row("trend", "Stock trend", 0, "Trend data unavailable", None, rule))
    else:
        reading = f"SPY {_pct(d20)} vs its 20-day average, {_pct(d50)} vs its 50-day"
        if d20 > 0 and d50 > 0:
            args = (2, "S&P 500 is above its 20-day and 50-day averages", "SPX above 20d/50d")
        elif d50 > 0:
            args = (1, "S&P 500 is above its 50-day average", "SPX above 50d")
        elif d20 < 0 and d50 < 0:
            args = (-2, "S&P 500 is below its 20-day and 50-day averages", "SPX below 20d/50d")
        else:
            args = (-1, "S&P 500 has not recovered above its 50-day average", "SPX trend mixed")
        rows.append(_row("trend", "Stock trend", args[0], args[1], reading, rule, args[2]))

    rule = "Below 350 bps: +1 · 350 to under 400 bps: 0 · 400 to under 475 bps: −1 · 475 bps or more: −2"
    if hy is None:
        rows.append(_row("credit", "Credit", 0, "Credit data unavailable", None, rule))
    else:
        if hy < 350:
            args = (1, "Credit markets are calm", "credit calm")
        elif hy >= 475:
            args = (-2, "Credit markets are under stress", "credit stress rising")
        elif hy >= 400:
            args = (-1, "Credit spreads are elevated", "credit spreads elevated")
        else:
            args = (0, "Credit spreads are in the neutral range", None)
        rows.append(_row("credit", "Credit", args[0], args[1], f"High-yield spread {_bps(hy)}", rule, args[2]))

    eased = peak is not None and drop is not None and peak >= 25 and drop >= 20
    # The engine tests peak/last-1 >= 20%, which is a 16.7% fall from the peak.
    rule = ("5-day high of 25 or more and at least 20% above today's VIX (a 16.7% fall): +1 · "
            "Otherwise above 35: −2 · Otherwise above 25: −1")
    if level is None:
        rows.append(_row("volatility", "Volatility", 0, "Volatility data unavailable", None, rule))
    else:
        reading = f"VIX {_vix(level)}" + (f", 5-day high {_vix(peak)}" if peak is not None and peak >= 25 else "")
        if eased:
            args = (1, "Volatility has eased after a spike", "volatility compressed after stress")
        elif level > 35:
            args = (-2, "Volatility is at panic levels", "VIX panic active")
        elif level > 25:
            args = (-1, "Volatility is elevated", "VIX elevated")
        else:
            args = (0, "Volatility is below the stress level", None)
        rows.append(_row("volatility", "Volatility", args[0], args[1], reading, rule, args[2]))

    rule = ("Crypto Fear & Greed 25 or lower with SPY up over 5 days: +1 · "
            "75 or higher with SPY up more than 5% over 20 days: −1")
    if fg is None:
        rows.append(_row("sentiment", "Sentiment", 0, "Sentiment data unavailable", None, rule))
    else:
        reading = f"Crypto Fear & Greed {fg:.0f}"
        if fg <= 25 and r5 is not None and r5 > 0:
            args = (1, "Stocks are rising while crypto sentiment is fearful", "fear despite price recovery")
            reading += f", SPY {_pct(r5)} over 5 days"
        elif fg >= 75 and r20 is not None and r20 > 5:
            args = (-1, "Stocks have run up while crypto sentiment is greedy", "sentiment stretched")
            reading += f", SPY {_pct(r20)} over 20 days"
        else:
            args = (0, "No sentiment signal", None)
        rows.append(_row("sentiment", "Sentiment", args[0], args[1], reading, rule, args[2]))

    rule = "ISM manufacturing below 50: −3 · Otherwise an inverted yield curve: −1"
    if ism is None:
        rows.append(_row("economy", "Economy", 0, "Manufacturing data unavailable", None, rule))
    else:
        reading = f"ISM manufacturing {ism:.1f}" + (f", yield curve {_bps(curve)}" if curve is not None else "")
        if ism < 50:
            args = (-3, "Manufacturing is contracting", "T1 macro trigger fired")
        elif curve is not None and curve < 0:
            args = (-1, "The yield curve is inverted", "curve inverted")
        else:
            args = (0, "No manufacturing or yield-curve warning", None)
        rows.append(_row("economy", "Economy", args[0], args[1], reading, rule, args[2]))

    if level is not None and level > 35 and fg is not None and fg < 25:
        timing = ("Add weakness", f"VIX is above 35 ({_vix(level)}) and crypto Fear & Greed is below 25 ({fg:.0f}), "
                  "which the rules read as a washout.")
    elif fg is not None and fg >= 75:
        timing = ("Wait", f"Crypto Fear & Greed is {fg:.0f}. The rules hold off at 75 or higher.")
    elif d20 is not None and d20 > 3:
        timing = ("Wait", f"SPY is {_pct(d20)} vs its 20-day average. The rules hold off above +3%.")
    elif d20 is not None and d20 < 0 and d50 is not None and d50 > 0:
        timing = ("Pullback watch", "SPY has dipped below its 20-day average but is still above its 50-day average. "
                  "The rules wait while this pullback plays out.")
    elif eased:
        timing = ("Acceptable", f"VIX has eased to {_vix(level) if level is not None else 'a lower level'} "
                  f"after reaching {_vix(peak)}.")
    elif fg is not None and fg <= 35 and r5 is not None and r5 > 0:
        timing = ("Acceptable", f"SPY is {_pct(r5)} over 5 days while crypto Fear & Greed is {fg:.0f}.")
    else:
        timing = ("Neutral", "No short-term signal to buy sooner or to wait.")
    return rows, timing


def _score_changes(assets, macro):
    """Nearest single-input moves that would change the score."""
    spy, vix = assets.get("SPY") or {}, assets.get("^VIX") or {}
    last, d20, d50 = _num(spy.get("last")), _num(spy.get("vs_20d_pct")), _num(spy.get("vs_50d_pct"))
    level, hy = _num(vix.get("last")), _num(macro.get("hy_oas_bps"))
    peak, drop = _num(vix.get("peak_5d")), _num(vix.get("drop_from_5d_peak_pct"))
    changes = []
    if last and d20 is not None and d50 is not None and min(d20, d50) > -99:
        ma20, ma50 = last / (1 + d20 / 100), last / (1 + d50 / 100)
        above = [f"${v:,.2f} ({name}-day average)" for v, name in sorted(((ma20, 20), (ma50, 50))) if v >= last]
        below = [f"${v:,.2f} ({name}-day average)" for v, name in sorted(((ma20, 20), (ma50, 50)), reverse=True) if v < last]
        if above:
            changes.append({"direction": "up", "text": f"SPY moves above {above[0]}."})
        if below:
            changes.append({"direction": "down", "text": f"SPY falls below {below[0]}."})
    if hy is not None:
        if hy >= 350:
            edge = 475 if hy >= 475 else 400 if hy >= 400 else 350
            changes.append({"direction": "up", "text": f"High-yield spreads narrow below {edge} bps (now {_bps(hy)})."})
        if 350 <= hy < 475:
            edge = 475 if hy >= 400 else 400
            changes.append({"direction": "down", "text": f"High-yield spreads widen to {edge} bps or more (now {_bps(hy)})."})
        elif hy < 350:
            changes.append({"direction": "down", "text": f"High-yield spreads widen to 350 bps or more (now {_bps(hy)})."})
    eased = peak is not None and drop is not None and peak >= 25 and drop >= 20
    if level is not None and not eased:
        if level > 25:
            edge = 35 if level > 35 else 25
            changes.append({"direction": "up", "text": f"VIX falls to {edge} or lower (now {_vix(level)})."})
        if level <= 35:
            edge = 35 if level > 25 else 25
            changes.append({"direction": "down", "text": f"VIX rises above {edge} (now {_vix(level)})."})
    return changes


def for_snapshot(snapshot):
    """Return the explanation, or None when it cannot be reconciled exactly."""
    try:
        assets, macro = snapshot.get("assets") or {}, snapshot.get("macro") or {}
        trust = snapshot.get("data_trust") or {}
        score = _num(snapshot.get("score"))
        if score is None or trust.get("executable") is False or not assets.get("SPY"):
            return None
        rows, (timing, reason) = _components(assets, macro)
        stance = "Favorable" if score >= 3 else "Mixed" if score >= 0 else "Unfavorable"
        matched = [row["source_reason"] for row in rows if row["source_reason"]]
        if (sum(row["points"] for row in rows) != score
                or sorted(matched) != sorted(snapshot.get("reasons") or [])
                or stance != snapshot.get("opportunity_label")
                or timing != snapshot.get("entry_timing")):
            return None
        return {
            "version": VERSION, "score": score, "score_min": SCORE_MIN, "score_max": SCORE_MAX,
            "stance": stance, "bands": BANDS, "components": rows,
            "timing": {"label": timing, "reason": reason, "affects_outlook": stance == "Favorable"},
            "score_changes": _score_changes(assets, macro), "context_only": CONTEXT_ONLY,
            "gauge_rules": GAUGE_RULES,
        }
    except (AttributeError, TypeError, ValueError):
        return None


_DOMINANCE = re.compile(r"Bitcoin dominance is \d+(?:\.\d+)?%")
_UNCONFIRMED = "but dominance has not confirmed."
_NO_LIVE = "but live Bitcoin dominance is unavailable to confirm it."


def label_estimated_dominance(crypto):
    """Say that a placeholder dominance value is not a live reading. Labels are unchanged."""
    if not isinstance(crypto, dict) or not isinstance(crypto.get("metrics"), dict):
        return crypto
    if crypto["metrics"].get("btc_dominance_is_estimate") is not True:
        return crypto

    def relabel(text):
        if not isinstance(text, str):
            return text
        text = _DOMINANCE.sub("Bitcoin dominance is a fixed placeholder and not a live reading", text)
        return text.replace(_UNCONFIRMED, _NO_LIVE)

    result = dict(crypto)
    if isinstance(crypto.get("positioning"), dict) and "detail" in crypto["positioning"]:
        result["positioning"] = {**crypto["positioning"], "detail": relabel(crypto["positioning"]["detail"])}
    if isinstance(crypto.get("narrative"), list):
        result["narrative"] = [{**row, "body": relabel(row["body"])} if isinstance(row, dict) and "body" in row
                               else row for row in crypto["narrative"]]
    return result
