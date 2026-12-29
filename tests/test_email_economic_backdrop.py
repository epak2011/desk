import legacy_email_template


def render(signals):
    snapshot = {"generated_at": "2026-12-16T14:20:00+00:00", "opportunity_action": "hold_off",
                "signals": signals, "crypto_regime": {"cycle": {"label": "Accumulation phase"}, "metrics": {}}}
    return legacy_email_template.render(snapshot, app_url="https://example.com",
                                        unsubscribe_url="https://example.com/unsubscribe")["text"]


def test_background_cell_uses_the_economic_backdrop():
    text = render({"t1_ism": "CLEAR", "t2_unemployment": "CLEAR"})
    grid = text.split("Morning Briefing", 1)[1].split("Today's Market", 1)[0]
    assert "Manufacturing expansion" in grid
    assert "No unemployment trigger" in grid
    assert "Accumulation phase" not in grid
    assert "ACCUMULATION PHASE" in text.split("Crypto", 1)[1]


def test_missing_economic_signals_are_unavailable():
    grid = render({}).split("Morning Briefing", 1)[1].split("Today's Market", 1)[0]
    assert "Background context · economic backdrop" in grid
    assert "Accumulation phase" not in grid
