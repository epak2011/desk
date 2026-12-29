from unittest import mock

import api_repository


def change(present):
    with mock.patch.object(api_repository, "_workspace_state", return_value={"watchlist": [], "_revision": "r"}), \
            mock.patch.object(api_repository, "patch_workspace", return_value={"ok": True}), \
            mock.patch.object(api_repository, "watchlist", return_value={"items": []}), \
            mock.patch.object(api_repository.backend_layer, "sync_watchlist_assets") as sync:
        api_repository.set_watchlist_ticker("user-a", "demo", present=present)
    return sync


def test_added_watchlist_ticker_joins_scheduled_refresh():
    change(True).assert_called_once_with(["DEMO"])


def test_removal_does_not_disable_the_shared_refresh_list():
    change(False).assert_not_called()
