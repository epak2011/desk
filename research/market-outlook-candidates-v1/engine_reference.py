# Copied verbatim from epak2011/desk worker.py at 6776e7d (unchanged from main) for verification only.
def _streamlit_regime_score(*, assets: dict, macro: dict) -> dict:
    """Canonical 2–12 week score ported from Streamlit's Market Regime engine."""
    spy, vix = assets.get("SPY", {}), assets.get("^VIX", {})
    spx20, spx50 = spy.get("vs_20d_pct"), spy.get("vs_50d_pct")
    ret5, ret20 = spy.get("return_5d_pct"), spy.get("return_20d_pct")
    vix_level, vix_peak5, vix_drop5 = vix.get("last"), vix.get("peak_5d"), vix.get("drop_from_5d_peak_pct")
    hy_bps, fg = macro.get("hy_oas_bps"), macro.get("fear_greed")
    ism = macro.get("ism")
    unemployment, unemployment_previous = macro.get("unemployment"), macro.get("unemployment_previous")
    t1 = "UNKNOWN" if ism is None else "WARNING" if ism < 50 else "CLEAR"
    rising = unemployment is not None and unemployment_previous is not None and unemployment > unemployment_previous
    falling = unemployment is not None and unemployment_previous is not None and unemployment < unemployment_previous
    if unemployment is None or unemployment_previous is None:
        t2 = "UNKNOWN"
    elif unemployment >= 4.2 and rising:
        t2 = "FIRING"
    elif unemployment is not None and unemployment >= 4.2 and falling:
        t2 = "RETREATING"
    elif unemployment is not None and unemployment >= 4.0 and rising:
        t2 = "APPROACHING"
    else:
        t2 = "CLEAR"
    if hy_bps is None:
        t3 = "UNKNOWN"
    elif hy_bps >= 600:
        t3 = "FIRING"
    elif hy_bps is not None and hy_bps >= 450:
        t3 = "ELEVATED"
    else:
        t3 = "CLEAR"
    curve = macro.get("yield_curve_bps")
    curve_state = "UNKNOWN" if curve is None else "INVERTED" if curve is not None and curve < 0 else "FLAT" if curve is not None and curve < 50 else "STEEPENING"

    score, drivers, risks = 0, [], []
    if spx20 is not None and spx50 is not None:
        if spx20 > 0 and spx50 > 0:
            score += 2; drivers.append("SPX above 20d/50d")
        elif spx50 > 0:
            score += 1; drivers.append("SPX above 50d")
        elif spx20 < 0 and spx50 < 0:
            score -= 2; risks.append("SPX below 20d/50d")
        else:
            score -= 1; risks.append("SPX trend mixed")
    if hy_bps is not None:
        if hy_bps < 350:
            score += 1; drivers.append("credit calm")
        elif hy_bps >= 475:
            score -= 2; risks.append("credit stress rising")
        elif hy_bps >= 400:
            score -= 1; risks.append("credit spreads elevated")
    if vix_peak5 is not None and vix_drop5 is not None and vix_peak5 >= 25 and vix_drop5 >= 20:
        score += 1; drivers.append("volatility compressed after stress")
    elif vix_level is not None and vix_level > 35:
        score -= 2; risks.append("VIX panic active")
    elif vix_level is not None and vix_level > 25:
        score -= 1; risks.append("VIX elevated")
    if fg is not None and fg <= 25 and ret5 is not None and ret5 > 0:
        score += 1; drivers.append("fear despite price recovery")
    elif fg is not None and fg >= 75 and ret20 is not None and ret20 > 5:
        score -= 1; risks.append("sentiment stretched")
    if t1 == "WARNING":
        score -= 3; risks.append("T1 macro trigger fired")
    elif curve_state == "INVERTED" and t1 == "CLEAR":
        score -= 1; risks.append("curve inverted")

    window = "Favorable" if score >= 3 else "Mixed" if score >= 0 else "Unfavorable"
    cluster_n = int(vix_level is not None and vix_level > 35) + int(fg is not None and fg < 25)
    if cluster_n >= 2:
        timing = "Add weakness"
    elif fg is not None and fg >= 75:
        timing = "Wait"
    elif spx20 is not None and spx20 > 3:
        timing = "Wait"
    elif spx20 is not None and spx20 < 0 and spx50 is not None and spx50 > 0:
        timing = "Pullback watch"
    elif (vix_peak5 is not None and vix_drop5 is not None and vix_peak5 >= 25 and vix_drop5 >= 20) or (fg is not None and fg <= 35 and ret5 is not None and ret5 > 0):
        timing = "Acceptable"
    else:
        timing = "Neutral"
    action = "Avoid" if window == "Unfavorable" else "Hold Off" if window == "Mixed" else "Wait" if timing in {"Wait", "Pullback watch"} else "Enter"
    return {"score": score, "window": window, "timing": timing, "action": action, "drivers": drivers, "risks": risks,
            "signals": {"t1_ism": t1, "t2_unemployment": t2, "t3_hy_oas": t3, "yield_curve": curve_state}}
