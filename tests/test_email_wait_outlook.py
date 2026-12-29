import legacy_email_template


def test_wait_outlook_is_shown():
    snapshot = {"generated_at": "2026-12-16T14:20:00+00:00", "opportunity_action": "wait"}
    text = legacy_email_template.render(snapshot, app_url="https://example.com",
                                        unsubscribe_url="https://example.com/unsubscribe")["text"]
    cell = text.split("Longer-term outlook · 2–12 weeks", 1)[1].split("Near-term timing", 1)[0]
    assert cell.strip() == "Wait"
