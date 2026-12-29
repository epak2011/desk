from unittest import mock

import pytest

import api_repository
import backend_layer

USER = "00000000-0000-0000-0000-000000000001"


def _patch(preferences, verified=USER):
    state = {"_revision": "r1", "notification_preferences": {"email": "owner@example.test"}}
    with mock.patch.object(api_repository, "_workspace_state", return_value=state), \
            mock.patch.object(api_repository, "workspace", return_value={}), \
            mock.patch.object(backend_layer, "db_connection", return_value=mock.MagicMock()), \
            mock.patch.object(backend_layer, "verified_email_account", return_value=verified), \
            mock.patch.object(api_repository.user_state_store, "save") as save:
        api_repository.patch_workspace(USER, {"notification_preferences": preferences})
        return save.call_args.args[2]["notification_preferences"]


@pytest.mark.parametrize("preferences", [
    "on",
    {"delivery_enabled": "maybe", "email": "owner@example.test"},
    {"market_briefing": "yes", "email": "owner@example.test"},
    {"email": 42},
])
def test_malformed_preferences_are_rejected(preferences):
    with pytest.raises(ValueError):
        _patch(preferences)


def test_delivery_requires_the_callers_verified_address():
    with pytest.raises(ValueError):
        _patch({"delivery_enabled": True, "market_briefing": True, "email": "other@example.test"}, verified=None)
    saved = _patch({"delivery_enabled": True, "market_briefing": True, "email": " Owner@Example.test "})
    assert saved["email"] == "owner@example.test"
    assert saved["delivery_enabled"] is True


def test_subscriber_queries_do_not_cast_stored_preferences():
    connection = mock.MagicMock()
    cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
    cursor.fetchall.return_value = []
    with mock.patch.object(backend_layer, "ensure_backend_schema"), \
            mock.patch.object(backend_layer, "db_connection", return_value=connection):
        backend_layer.notification_users(channel="market_briefing")
        backend_layer.claim_notifications()
    for call in cursor.execute.call_args_list:
        assert "::boolean" not in call.args[0]
