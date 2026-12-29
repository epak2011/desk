import legacy_email_template


def _render(**extra):
    snapshot = {"generated_at": "2026-12-16T14:20:00+00:00", "opportunity_action": "enter", **extra}
    return legacy_email_template.render(snapshot, app_url="https://example.com", unsubscribe_url="https://example.com/unsubscribe")


def test_email_identifies_its_snapshot():
    message = _render(snapshot_id="abc123def456")
    assert "Snapshot abc123def456" in message["html"]
    assert "Snapshot abc123def456" in message["text"]
    assert "Captured 09:20 AM EST" in message["text"]


def test_email_without_snapshot_id_omits_the_label():
    assert "Snapshot None" not in _render()["text"]
