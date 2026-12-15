import logging
import importlib.util
import asyncio
import copy
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import AsyncMock, Mock, patch
import zipfile

from steam_fixtures import write_shortcuts

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py_modules"))
if os.name == "nt":
    sys.modules.setdefault("pwd", types.SimpleNamespace())
sys.modules.setdefault("decky", types.SimpleNamespace(DECKY_PLUGIN_DIR=str(ROOT), logger=logging.getLogger("decky")))
spec = importlib.util.spec_from_file_location("waydroid_backend", ROOT / "main.py")
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.home = Path(self.directory.name)
        self.plugin = backend.Plugin()
        self.plugin._user = lambda: ("user", 1000, self.home)
        self.path = self.home / "shortcuts.vdf"
        self.plugin._shortcuts_path = lambda home, account_id: self.path
        self.state = backend.StateStore.defaults()
        self.history["shortcuts"]["example.app"] = 123
        self.plugin._load_state = lambda home: self.state
        self.plugin._save_state = lambda home, state: setattr(self, "state", state)
        self.plugin._service_running = lambda: True

    @property
    def history(self):
        return backend.StateStore.account(self.state, 1)

    def tearDown(self):
        self.directory.cleanup()

    def test_cancelled_install_holds_package_lock_until_cleanup_finishes(self):
        started, finish = threading.Event(), threading.Event()

        def install(value):
            started.set()
            self.assertTrue(finish.wait(5))

        async def exercise():
            self.plugin._package_lock = asyncio.Lock()
            self.plugin._install_package = install
            self.plugin._run = Mock()
            task = asyncio.create_task(self.plugin.install_package("game.apk"))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                task.cancel()
                stop = asyncio.create_task(self.plugin.stop_service())
                await asyncio.sleep(0)
                self.plugin._run.assert_not_called()
                self.assertTrue(self.plugin._package_lock.locked())
                finish.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                await stop
                self.plugin._run.assert_called_once_with(["systemctl", "stop", backend.SERVICE])
            finally:
                finish.set()

        asyncio.run(exercise())

    def test_frame_limit_is_prepared_before_starting_activity(self):
        calls = []

        async def sync(**kwargs):
            calls.append(("limit", kwargs))

        async def show(launch):
            calls.append(("show", launch))

        self.plugin._sync_runtime = sync
        self.plugin._session = types.SimpleNamespace(show=show)
        self.plugin._runtime_updates = Mock()
        launch = types.SimpleNamespace(request=types.SimpleNamespace(package="example.game"))
        asyncio.run(self.plugin._present_launch(launch))
        self.assertEqual(calls, [
            ("limit", {"force_frame_limit": True, "package": "example.game", "prepare": True}),
            ("show", launch), ("limit", {"package": "example.game"}),
        ])
        self.plugin._runtime_updates.notify.assert_called_once_with()

    def test_unavailable_frame_limiter_does_not_prevent_app_launch(self):
        self.plugin._sync_runtime = AsyncMock(side_effect=RuntimeError("unsupported SDK"))
        self.plugin._session = types.SimpleNamespace(show=AsyncMock())
        self.plugin._runtime_updates = Mock()
        launch = types.SimpleNamespace(request=types.SimpleNamespace(package="example.game"))
        with patch.object(backend.decky, "logger", Mock(), create=True):
            asyncio.run(self.plugin._present_launch(launch))
        self.plugin._session.show.assert_awaited_once_with(launch)

    def test_full_shortcut_does_not_set_a_package_policy(self):
        self.plugin._sync_runtime = AsyncMock()
        self.plugin._session = types.SimpleNamespace(show=AsyncMock())
        self.plugin._runtime_updates = Mock()
        launch = types.SimpleNamespace(request=types.SimpleNamespace(package=None))
        asyncio.run(self.plugin._present_launch(launch))
        self.plugin._sync_runtime.assert_awaited_once_with(force_frame_limit=True, package=None, prepare=True)

    def test_companion_link_requires_enabled_screen_and_installed_distinct_apps(self):
        self.plugin._desktop_entries = lambda: [{"package": "example.app"}, {"package": "other.app"}]
        with self.assertRaisesRegex(RuntimeError, "Enable"):
            asyncio.run(self.plugin.set_companion_app("example.app", "other.app"))
        self.state["secondScreen"]["apps"]["example.app"] = True
        for companion in ("example.app", "missing.app", "bad/package", 12):
            with self.subTest(companion=companion), self.assertRaises(RuntimeError):
                asyncio.run(self.plugin.set_companion_app("example.app", companion))
        asyncio.run(self.plugin.set_companion_app("example.app", "other.app"))
        self.assertEqual(self.state["companions"], {"example.app": "other.app"})
        self.state["secondScreen"]["apps"].clear()
        asyncio.run(self.plugin.set_companion_app("example.app", None))
        self.assertEqual(self.state["companions"], {})

    def test_app_list_uses_cached_package_metadata_and_ignores_invalid_exports(self):
        applications = self.home / ".local/share/applications"
        applications.mkdir(parents=True)
        (applications / "waydroid.example.app.desktop").write_text(
            "[Desktop Entry]\nName=Example\nExec=waydroid app launch example.app\n", encoding="utf-8")
        (applications / "waydroid.example.bad.desktop").write_bytes(b"\xff")
        self.state["removableApps"] = ["example.app"]
        self.plugin._initialized = lambda: True
        self.plugin._removable_packages = lambda: self.fail("Reading the app list started an Android command")
        apps = self.plugin._list_apps()
        self.assertEqual([app["package"] for app in apps], ["example.app"])
        self.assertTrue(apps[0]["removable"])

    def test_gapps_initialization_retries_only_when_ota_channels_are_missing(self):
        with patch.object(backend, "WAYDROID_DIR", self.home):
            command = ["waydroid", "init", "--system_type", "GAPPS"]
            (self.home / "waydroid.cfg").touch()

            def run(args, report):
                if args == command:
                    raise RuntimeError("ERROR: You must provide 'System OTA' and 'Vendor OTA' URLs.")
                self.assertEqual(args, [
                    *command,
                    "--system_channel", "https://ota.waydro.id/system",
                    "--vendor_channel", "https://ota.waydro.id/vendor",
                ])
                (self.home / "rootfs").mkdir()
                return ""

            with patch.object(backend, "run_init", side_effect=run):
                self.plugin._install_gapps()
            self.assertTrue(self.plugin._initialized())

    def test_gapps_initialization_preserves_other_cli_errors(self):
        self.plugin._initialized = lambda: False
        with patch.object(backend, "run_init", return_value="Image download failed") as run:
            with self.assertRaisesRegex(RuntimeError, "Image download failed"):
                self.plugin._install_gapps()
            run.assert_called_once()

    def test_image_setup_preserves_existing_android_preferences(self):
        (self.home / ".local/share/waydroid/data").mkdir(parents=True)
        self.plugin._initialized = lambda: True
        self.plugin._package_session = lambda progress, **kwargs: nullcontext()
        self.plugin._set_initial_locale = lambda *args: self.fail("Setup changed existing language preferences")
        self.plugin._wait_for_app_entries = lambda *args: None
        with (patch.object(self.plugin, "_install_gapps") as initialize,
              patch.object(backend, "set_media_volume_max") as volume):
            self.assertEqual(self.plugin._initialize_image("pt-BR"), {"languageSet": True, "mediaVolumeSet": True})
            initialize.assert_not_called()
            volume.assert_not_called()

    def test_image_setup_waits_for_all_launchable_apps_to_be_exported(self):
        directory = self.home / ".local/share/applications"
        directory.mkdir(parents=True)
        (directory / "waydroid.example.first.desktop").touch()
        commands = []

        def run(command, *, timeout):
            commands.append(command)
            if len(commands) == 2:
                (directory / "waydroid.example.second.desktop").touch()
            return (
                "Name: First\npackageName: example.first\ncategories:\n\tandroid.intent.category.LAUNCHER\n"
                "Name: Service\npackageName: example.service\ncategories:\n\tandroid.intent.category.DEFAULT\n"
                "Name: Second\npackageName: example.second\ncategories:\n\tandroid.intent.category.LAUNCHER"
            )

        self.plugin._run = run
        with patch.object(backend.time, "sleep"):
            self.plugin._wait_for_app_entries("user", 1000, self.home)
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][-3:], ["waydroid", "app", "list"])

    @patch.object(backend.decky, "logger", create=True)
    def test_install_confirmation_replies_require_current_target_token_and_one_boolean_decision(self, logger):
        event, decision = threading.Event(), []
        self.plugin._install_confirmation = ("app.apk", "current", event, decision)
        for target, token, answer in (("other.apk", "current", True), ("app.apk", "stale", True), ("app.apk", "current", "true")):
            with self.assertRaisesRegex(RuntimeError, "VERIFICATION_UNAVAILABLE"):
                asyncio.run(self.plugin.confirm_package_install(target, token, answer))
        self.assertFalse(event.is_set())
        asyncio.run(self.plugin.confirm_package_install("app.apk", "current", False))
        self.assertEqual(decision, [False])
        self.assertTrue(event.is_set())
        with self.assertRaisesRegex(RuntimeError, "VERIFICATION_UNAVAILABLE"):
            asyncio.run(self.plugin.confirm_package_install("app.apk", "current", True))
        self.assertEqual(logger.warning.call_count, 4)

    def test_app_shortcut_matches_wrapper_and_package(self):
        write_shortcuts(self.path, {"0": (0, {
            "exe": (1, str(self.plugin._launcher())), "appid": (2, 123),
            "appname": (1, "An App"),
            "LaunchOptions": (1, "/usr/libexec/armada/armada-game-launch %command% app example.app"),
        })})
        self.assertEqual(self.plugin._shortcut_ids(self.home, 1), {"example.app": 123})
        write_shortcuts(self.path, {})
        self.assertEqual(self.plugin._shortcut_ids(self.home, 1), {})

    def test_same_name_with_a_different_executable_is_not_owned(self):
        entry = self.home / ".local/share/applications/waydroid.example.app.desktop"
        entry.parent.mkdir(parents=True)
        entry.write_text("[Desktop Entry]\nName=An App\nExec=waydroid app launch example.app\n")
        write_shortcuts(self.path, {"0": (0, {
            "Exe": (1, "/usr/bin/unrelated"), "appid": (2, 123),
            "AppName": (1, "An App"), "LaunchOptions": (1, "app example.app"),
        })})
        self.assertEqual(self.plugin._shortcut_ids(self.home, 1), {})

    def test_new_shortcuts_use_only_the_bundled_launcher(self):
        shortcut = self.plugin._shortcut_details(1, "Example", "example.app")
        self.assertEqual(shortcut["exe"], str(self.plugin._launcher()))
        self.assertEqual(shortcut["launchOptions"], "app example.app")

    def test_shortcut_repairs_preserve_existing_wrappers_and_custom_names(self):
        self.plugin._desktop_entries = lambda **kwargs: [{"package": "example.app", "name": "Example"}]
        write_shortcuts(self.path, {
            "0": (0, {"Exe": (1, str(self.plugin._launcher())), "appid": (2, 123),
                      "AppName": (1, "waydroid-launcher"), "LaunchOptions": (1, "app example.app")}),
            "1": (0, {"Exe": (1, str(self.plugin._launcher())), "appid": (2, 456),
                      "AppName": (1, "Custom name"), "LaunchOptions": (1, "/usr/libexec/armada/armada-game-launch %command% full")}),
            "2": (0, {"Exe": (1, "/usr/bin/unrelated"), "appid": (2, 789),
                      "AppName": (1, "waydroid-launcher"), "LaunchOptions": (1, "app example.app")}),
        })
        self.assertEqual(self.plugin._legacy_shortcuts(1), [
            {"appId": 123, "name": "Example"},
        ])

    def test_third_party_packages_are_queried_with_waydroid_argument_separator(self):
        def run(args, **kwargs):
            if args[2:3] != ["--"]:
                raise RuntimeError("unrecognized arguments: -3")
            return "package:example.app\npackage:another.app\n"
        self.plugin._run = run
        self.assertEqual(self.plugin._removable_packages(), {"example.app", "another.app"})

    def test_library_refresh_queries_android_only_after_a_registry_or_guest_change(self):
        self.plugin._initialized = lambda: True
        query = Mock(side_effect=[RuntimeError("WAYDROID_NOT_RUNNING"), set(), set(), set()])
        self.plugin._removable_packages = query
        entry = types.SimpleNamespace(st_ino=11, st_ctime_ns=2)
        with patch.object(backend, "container_identity", return_value=(45, "12")) as guest, patch.object(Path, "stat", return_value=entry):
            self.plugin._refresh_removable_packages()
            self.plugin._refresh_removable_packages()
            self.plugin._refresh_removable_packages()
            self.assertEqual(query.call_count, 2)
            entry.st_ctime_ns += 1
            self.plugin._refresh_removable_packages()
            guest.return_value = (45, "15")
            self.plugin._refresh_removable_packages()
            self.assertEqual(query.call_count, 4)

    def test_offline_polling_never_activates_waydroid_dbus_service(self):
        self.plugin._service_running = lambda: False
        self.plugin._run = lambda *args, **kwargs: self.fail("Offline check contacted Waydroid")
        self.state["removableApps"] = ["example.app"]
        self.assertEqual(self.plugin._removable_packages(), {"example.app"})
        with self.assertRaisesRegex(RuntimeError, "WAYDROID_NOT_RUNNING"):
            self.plugin._removable_packages(allow_cached=False)
        with self.assertRaisesRegex(RuntimeError, "WAYDROID_NOT_RUNNING"):
            self.plugin._require_session()

    def test_native_shortcut_field_casing_and_changed_ids_are_resolved(self):
        write_shortcuts(self.path, {"0": (0, {
            "Exe": (1, str(self.plugin._launcher())), "appid": (2, 456),
            "AppName": (1, "Example"), "LaunchOptions": (1, "app example.app"),
        })})
        self.assertEqual(self.plugin._shortcut_ids(self.home, 1), {"example.app": 456})
        self.history.update({"autoAddApps": True, "observedApps": ["example.app"], "pendingApps": []})
        self.plugin._initialized = lambda: False
        self.plugin._desktop_entries = lambda **kwargs: []
        self.assertEqual(self.plugin._pending_auto_shortcuts(1, [456]), [])
        self.assertEqual(self.history["shortcuts"], {"example.app": 456})
        self.assertEqual(self.history["removedShortcuts"], [])

    def test_switching_accounts_does_not_reconcile_another_library(self):
        self.history.update({"autoAddApps": True, "removedShortcuts": ["example.hidden"]})
        other = backend.StateStore.account(self.state, 2)
        other["shortcuts"]["example.app"] = 456
        self.plugin._initialized = lambda: False
        self.plugin._pending_auto_shortcuts(2, [])
        self.assertEqual(other["removedShortcuts"], ["example.app"])
        self.assertEqual(self.history["shortcuts"], {"example.app": 123})
        self.assertEqual(self.history["removedShortcuts"], ["example.hidden"])
        self.assertTrue(self.history["autoAddApps"])

    def test_legacy_history_only_migrates_to_a_single_known_account(self):
        for accounts in ({1}, {1, 2}):
            state = backend.StateStore.defaults()
            state["legacy"] = {**backend.StateStore.shortcut_defaults(), "autoAddApps": True,
                               "removedShortcuts": ["example.hidden"]}
            with patch.object(backend, "known_accounts", return_value=accounts):
                history = self.plugin._account_state(self.home, state, 1)
            self.assertEqual(history["autoAddApps"], len(accounts) == 1)
            self.assertEqual(history["removedShortcuts"], ["example.hidden"] if len(accounts) == 1 else [])
            self.assertNotIn("legacy", state)

    def test_live_library_removal_stays_removed_until_uninstall_and_reinstall(self):
        self.history.update({"autoAddApps": True, "observedApps": ["example.app"], "pendingApps": []})
        self.plugin._initialized = lambda: False
        self.plugin._desktop_entries = lambda **kwargs: [
            {"name": "Example", "package": "example.app", "shortcutId": None, "iconPath": ""},
        ]
        self.assertEqual(self.plugin._pending_auto_shortcuts(1, []), [])
        self.assertEqual(self.history["shortcuts"], {})
        self.assertIn("example.app", self.history["removedShortcuts"])
        self.plugin._run = lambda args, **kwargs: "package:example.app" if "list" in args else "Success"
        self.plugin._remove_installed_package("example.app", 1)
        pending = self.plugin._pending_auto_shortcuts(1, [])
        self.assertEqual([item["key"] for item in pending], ["example.app"])

    def test_package_poll_does_not_overwrite_uninstall_history_cleanup(self):
        self.history.update({"observedApps": ["example.app"], "removedShortcuts": ["example.app"]})
        self.plugin._load_state = lambda home: copy.deepcopy(self.state)
        def run(*args, **kwargs):
            self.history.update({"observedApps": [], "removedShortcuts": [], "shortcuts": {}})
            return "package:another.app"
        self.plugin._run = run
        self.plugin._removable_packages()
        self.assertEqual(self.history["observedApps"], [])
        self.assertEqual(self.history["removedShortcuts"], [])
        self.assertEqual(self.history["shortcuts"], {})

    def test_stopped_android_keeps_menu_metadata_but_cannot_authorize_uninstall(self):
        self.plugin._run = lambda *args, **kwargs: "package:example.app"
        self.assertEqual(self.plugin._removable_packages(), {"example.app"})
        self.plugin._run = lambda *args, **kwargs: "WayDroid container is STOPPED"
        self.assertEqual(self.plugin._removable_packages(), {"example.app"})
        with self.assertRaisesRegex(RuntimeError, "WAYDROID_NOT_RUNNING"):
            self.plugin._remove_installed_package("example.app", 1)

    def test_uninstall_checks_package_manager_success_before_removing_the_entry(self):
        write_shortcuts(self.path, {"0": (0, {
            "exe": (1, str(self.plugin._launcher())), "appid": (2, 123),
            "LaunchOptions": (1, "app example.app"),
        })})
        entry = self.home / ".local/share/applications/waydroid.example.app.desktop"
        entry.parent.mkdir(parents=True)
        entry.write_text("app")
        result = "Failure [DELETE_FAILED_INTERNAL_ERROR]"
        def run(args, **kwargs):
            if args[3:7] == ["pm", "list", "packages", "-3"]:
                return "package:example.app"
            self.assertEqual(args, ["waydroid", "shell", "--", "pm", "uninstall", "example.app"])
            return result
        self.plugin._run = run
        with self.assertRaises(RuntimeError):
            self.plugin._remove_installed_package("example.app", 1)
        self.assertTrue(entry.exists())
        result = "Success"
        self.assertEqual(self.plugin._remove_installed_package("example.app", 1), 123)
        self.assertFalse(entry.exists())

    def test_uninstall_queues_each_accounts_shortcut_and_survives_backend_reload(self):
        paths = {1: self.home / "first.vdf", 2: self.home / "second.vdf"}
        for account, app_id in ((1, 123), (2, 456)):
            write_shortcuts(paths[account], {"0": (0, {
                "exe": (1, str(self.plugin._launcher())), "appid": (2, app_id),
                "LaunchOptions": (1, "app example.app"),
            })})
        self.plugin._shortcuts_path = lambda home, account_id: paths[account_id]
        self.plugin._load_state = lambda home: backend.StateStore(home).load()
        self.plugin._save_state = lambda home, state: backend.StateStore(home).save(state)
        self.plugin._run = lambda args, **kwargs: "package:example.app" if "list" in args else "Success"
        with patch.object(backend, "known_accounts", return_value={1, 2}), patch("waydroid_manager.state.os.chown", create=True):
            self.assertEqual(self.plugin._remove_installed_package("example.app", 1), 123)
            fresh = backend.Plugin()
            fresh._user = self.plugin._user
            fresh._shortcuts_path = self.plugin._shortcuts_path
            self.assertEqual(fresh._pending_shortcut_removals(1, None), {"ids": [], "waiting": True})
            self.assertEqual(fresh._pending_shortcut_removals(1, [123]), {"ids": [123], "waiting": False})
            self.assertEqual(fresh._pending_shortcut_removals(1, [123]), {"ids": [123], "waiting": False})
            self.assertEqual(fresh._pending_shortcut_removals(1, []), {"ids": [123], "waiting": False})
            write_shortcuts(paths[1], {})
            self.assertEqual(fresh._pending_shortcut_removals(1, []), {"ids": [], "waiting": False})
            self.assertEqual(fresh._pending_shortcut_removals(2, [456]), {"ids": [456], "waiting": False})
            write_shortcuts(paths[2], {"0": (0, {"exe": (1, "/usr/bin/other"), "appid": (2, 456)})})
            self.assertEqual(fresh._pending_shortcut_removals(2, [456]), {"ids": [], "waiting": False})

    def test_reinstall_waits_for_old_shortcut_cleanup_before_automatic_add(self):
        self.history.update({"autoAddApps": True, "shortcuts": {}, "pendingRemovals": {"123": "example.app"}})
        self.plugin._initialized = lambda: False
        apps = [{"package": "example.app", "name": "Example", "iconPath": "", "shortcutId": 123}]
        self.plugin._desktop_entries = lambda **kwargs: apps
        self.assertEqual(self.plugin._pending_auto_shortcuts(1, [123]), [])
        self.assertEqual(self.history["pendingApps"], ["example.app"])
        self.assertEqual(self.plugin._pending_shortcut_removals(1, []), {"ids": [], "waiting": False})
        apps[0]["shortcutId"] = None
        self.assertEqual([item["key"] for item in self.plugin._pending_auto_shortcuts(1, [])], ["example.app"])

    def test_image_removal_preserves_queued_cleanup_after_resetting_preferences(self):
        self.history["autoAddApps"] = True
        self.history["pendingRemovals"]["234"] = "example.older"
        self.state["removableApps"] = ["example.app"]
        self.plugin._run = lambda *args, **kwargs: ""
        image = self.home.resolve() / "image"
        image.mkdir()
        with patch.object(backend, "WAYDROID_DIR", image), patch.object(backend, "require_unmounted"), patch.object(backend.decky, "logger", create=True):
            self.assertEqual(self.plugin._remove_image(1), [123, 234])
        self.assertFalse(image.exists())
        self.assertFalse(self.history["autoAddApps"])
        self.assertEqual(self.state["removableApps"], [])
        self.assertEqual(self.history["pendingRemovals"], {"123": "example.app", "234": "example.older"})

    def test_image_removal_includes_app_shortcut_omitted_from_live_library(self):
        self.history["removedShortcuts"] = ["example.app"]
        write_shortcuts(self.plugin._shortcuts_path(self.home, 1), {
            "0": (0, {"exe": (1, str(self.plugin._launcher())), "appid": (2, 123),
                      "LaunchOptions": (1, "app example.app")}),
            "1": (0, {"exe": (1, "/usr/bin/other"), "appid": (2, 456)}),
        })
        self.plugin._run = lambda *args, **kwargs: ""
        image = self.home.resolve() / "image"
        image.mkdir()
        with patch.object(backend, "WAYDROID_DIR", image), patch.object(backend, "require_unmounted"), patch.object(backend.decky, "logger", create=True):
            self.assertEqual(self.plugin._remove_image(1), [123])
        self.assertEqual(self.plugin._pending_shortcut_removals(1, [456]), {"ids": [123], "waiting": False})

    def test_apk_install_rejects_android_failure_and_cleans_staging(self):
        apk = self.home / "app.apk"
        with zipfile.ZipFile(apk, "w") as archive:
            archive.writestr("AndroidManifest.xml", b"manifest")
        self.plugin._initialized = lambda: True
        self.plugin._package_session = lambda progress, **kwargs: nullcontext()
        (self.home / ".local/share/waydroid/data/local/tmp").mkdir(parents=True)
        def run(args, **kwargs):
            if args[0] == "lxc-attach":
                self.assertEqual(args[9], "install-write")
                self.assertEqual(args[-1], "-")
                self.assertTrue(kwargs["stdin"].read())
                return "Failure [INSTALL_FAILED_INVALID_APK]"
            if args[4] == "install-create":
                return "Success: created install session [42]"
            if args[4] == "install-abandon":
                return "Success"
            self.fail(f"Unexpected command: {args}")
        self.plugin._run = run
        with self.assertRaisesRegex(RuntimeError, "INSTALL_FAILED_INVALID_APK"):
            self.plugin._install_package(str(apk))
        self.assertEqual(list((self.home / ".local/share/waydroid/data/local/tmp").glob("waydroid-manager-*")), [])

    def test_invalid_apk_archive_is_rejected_before_android_install(self):
        apk = self.home / "bad.apk"
        apk.write_text("not an APK")
        self.plugin._initialized = lambda: True
        self.plugin._run = lambda *args, **kwargs: "Session:\tRUNNING"
        with self.assertRaisesRegex(RuntimeError, "INVALID_PACKAGE_ARCHIVE"):
            self.plugin._install_package(str(apk))

    def test_invalid_archive_is_rejected_without_starting_android(self):
        apk = self.home / "app.apk"
        apk.write_text("invalid")
        self.plugin._initialized = lambda: True
        self.plugin._package_session = lambda progress, **kwargs: self.fail("Invalid file started Android")
        with self.assertRaisesRegex(RuntimeError, "INVALID_PACKAGE_ARCHIVE"):
            self.plugin._install_package(str(apk))

    def test_successful_uninstall_forgets_manual_removal_and_reinstall_can_auto_add(self):
        self.history.update({
            "autoAddApps": True,
            "observedApps": ["example.app", "another.app"],
            "pendingApps": ["example.app"],
            "removedShortcuts": ["example.app"],
            "shortcuts": {"example.app": 123, "another.app": 456},
        })
        result = "Failure [DELETE_FAILED_INTERNAL_ERROR]"
        self.plugin._run = lambda args, **kwargs: "package:example.app" if "list" in args else result
        with self.assertRaises(RuntimeError):
            self.plugin._remove_installed_package("example.app", 1)
        self.assertIn("example.app", self.history["removedShortcuts"])
        self.assertIn("example.app", self.history["observedApps"])
        self.assertEqual(self.history["shortcuts"]["example.app"], 123)

        result = "Success"
        self.assertIsNone(self.plugin._remove_installed_package("example.app", 1))
        self.assertEqual(self.history["shortcuts"], {"another.app": 456})
        for key in ("observedApps", "pendingApps", "removedShortcuts", "removableApps"):
            self.assertNotIn("example.app", self.state[key] if key == "removableApps" else self.history[key])
        self.assertTrue(self.history["autoAddApps"])

        self.plugin._initialized = lambda: False
        self.plugin._desktop_entries = lambda **kwargs: [
            {"name": "Example", "package": "example.app", "shortcutId": None, "iconPath": ""},
            {"name": "Another", "package": "another.app", "shortcutId": 456, "iconPath": ""},
        ]
        pending = self.plugin._pending_auto_shortcuts(1)
        self.assertEqual([shortcut["key"] for shortcut in pending], ["example.app"])


class LauncherIconTests(unittest.TestCase):
    def setUp(self):
        self.plugin = backend.Plugin()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.entries = self.home / ".local/share/applications"
        self.icons = self.home / ".local/share/waydroid/data/icons"
        self.entries.mkdir(parents=True)
        self.icons.mkdir(parents=True)
        self.plugin._user = lambda: ("user", 1000, self.home)
        self.plugin._data_home = lambda home, uid: self.home / ".local/share"

    def add_entry(self, package, icon=True):
        (self.entries / f"waydroid.{package}.desktop").write_text(
            f"[Desktop Entry]\nName=App\nExec=waydroid app launch {package}\nIcon={self.icons / (package + '.png')}\n")
        if icon:
            (self.icons / f"{package}.png").write_bytes(b"icon")

    def test_launcher_entry_is_new_only_for_a_short_while(self):
        self.add_entry("example.app")
        self.assertTrue(self.plugin._entry_is_new(self.home, "example.app"))
        old = time.time() - backend.ICON_WAIT_SECONDS - 1
        os.utime(self.entries / "waydroid.example.app.desktop", (old, old))
        self.assertFalse(self.plugin._entry_is_new(self.home, "example.app"))
        self.assertFalse(self.plugin._entry_is_new(self.home, "missing.app"))

    def test_artwork_waits_for_a_new_apps_icon_file_and_high_resolution_export(self):
        self.add_entry("example.app", icon=False)
        self.plugin._shortcut_ids = lambda *args: {"example.app": 7}
        self.plugin._shortcuts_path = lambda home, account: self.home / "userdata/config/shortcuts.vdf"
        self.plugin._validate_shortcut_key = lambda key: None
        self.plugin._load_state = lambda home: {"artwork": {}, "companions": {}}
        exported = []
        self.plugin._artwork_icon = lambda home, package, icon: exported.append(icon) or (icon, False)
        with patch.object(backend, "container_identity", return_value=(1, "x")):
            self.assertEqual(self.plugin._shortcut_artwork(1, "example.app", 7)["roles"], [])
            self.assertEqual(exported, [])
            (self.icons / "example.app.png").write_bytes(b"icon")
            self.assertEqual(self.plugin._shortcut_artwork(1, "example.app", 7)["roles"], [])
            self.assertEqual(len(exported), 1)
        with patch.object(backend, "container_identity", return_value=None):
            self.assertTrue(self.plugin._shortcut_artwork(1, "example.app", 7)["roles"])

    def test_new_launcher_icons_are_exported_once_their_files_exist(self):
        self.add_entry("example.app", icon=False)
        exported = []
        self.plugin._artwork_icon = lambda home, package, icon: exported.append(package) or (icon, True)
        def create_icon(seconds):
            (self.icons / "example.app.png").write_bytes(b"icon")
        with patch.object(backend.time, "sleep", side_effect=create_icon):
            self.plugin._warm_launcher_icons(self.home, {"example.app"})
        self.assertEqual(exported, ["example.app"])

    def test_waiting_for_launcher_icons_is_bounded(self):
        self.plugin._artwork_icon = lambda *args: self.fail("No icon was available")
        with patch.object(backend, "ICON_WAIT_SECONDS", 0):
            self.plugin._warm_launcher_icons(self.home, {"missing.app"})


class PackageSessionTests(unittest.TestCase):
    def setUp(self):
        self.plugin = backend.Plugin()
        self.plugin._initialized = lambda: True
        self.plugin._user = lambda: ("user", 1000, Path("/home/user"))
        self.socket = patch.object(backend, "steam_wayland_socket", return_value=Path("gamescope-primary"))
        self.socket.start()
        self.addCleanup(self.socket.stop)
        guard = patch.object(backend, "keep_package_guest_running", return_value=nullcontext())
        guard.start()
        self.addCleanup(guard.stop)
        self.plugin._service_running = lambda: self.service_active
        self.service_active = True
        self.session_running = False
        self.unit_state = "active"
        self.booted = "1"
        self.commands = []
        self.removed = []
        self.plugin._run = self.run_command
        self.plugin._remove_installed_package = self.remove
        retry_delay = patch.object(backend, "SESSION_RETRY_DELAY_SECONDS", 0)
        retry_delay.start()
        self.addCleanup(retry_delay.stop)

    def run_command(self, command, **kwargs):
        self.commands.append(command)
        if command[0] == "pgrep":
            raise RuntimeError("")
        if command == ["systemctl", "start", backend.SERVICE]:
            self.service_active = True
        if command == ["systemctl", "stop", backend.SERVICE]:
            self.service_active = False
        if command == ["waydroid", "status"]:
            return "Session: RUNNING" if self.session_running else "Session: STOPPED"
        if "ANDROID_READY" in command[-1]:
            return "ANDROID_READY" if self.booted == "1" else ""
        if command[-3:] == ["package", "path", "android"]:
            return "package:/system/framework/framework-res.apk"
        if "show" in command:
            return self.unit_state
        return ""

    def remove(self, package, account_id):
        self.removed.append(package)
        return 123

    def test_running_session_is_reused_and_left_running(self):
        self.session_running = True
        self.assertEqual(self.plugin._uninstall_package("example.app"), 123)
        self.assertEqual(self.commands[0], ["waydroid", "status"])
        self.assertIn("get-started-user-state", self.commands[1][-1])
        self.assertEqual(self.removed, ["example.app"])

    def test_booted_but_locked_user_is_waited_for_before_package_work(self):
        self.session_running = True
        with (patch.object(backend, "android_user_ready", side_effect=[False, True]) as ready,
              patch.object(backend.time, "sleep") as wait):
            self.plugin._uninstall_package("example.app")
        self.assertEqual(ready.call_count, 2)
        wait.assert_called_once_with(1)
        self.assertEqual(self.removed, ["example.app"])

    def test_booted_guest_waits_for_its_configured_verifier_before_package_work(self):
        self.session_running = True
        with (patch.object(backend, "package_manager_ready", side_effect=[False, True]) as ready,
              patch.object(backend.time, "sleep") as wait):
            with self.plugin._package_session(verify=True):
                pass
        self.assertEqual(ready.call_count, 2)
        ready.assert_called_with(self.plugin._run, verify=True)
        wait.assert_called_once_with(1)

    def test_fresh_and_existing_image_setup_check_the_vendor_overlay(self):
        for existing in (False, True):
            with self.subTest(existing=existing):
                self.plugin._initialized = lambda: existing
                self.session_running = existing
                with (patch.object(self.plugin, "_install_gapps", side_effect=lambda: setattr(self.plugin, "_initialized", lambda: True)) as install,
                      patch.object(self.plugin, "_wait_for_app_entries"),
                      patch.object(backend, "set_media_volume_max") as volume,
                      patch.object(backend, "vendor_overlay_warning") as check):
                    check.return_value = None
                    self.assertEqual(self.plugin._initialize_image(None), {"languageSet": True, "mediaVolumeSet": True})
                    self.assertEqual(install.call_count, int(not existing))
                    self.assertEqual(volume.call_count, int(not existing))
                    check.assert_called_once_with(backend.WAYDROID_DIR)

    def test_running_but_unready_session_is_waited_for_and_preserved(self):
        self.session_running = True
        self.booted = "0"
        def boot(*_):
            self.booted = "1"
        with patch.object(backend.time, "sleep", side_effect=boot):
            self.plugin._uninstall_package("example.app")
        self.assertEqual(self.removed, ["example.app"])
        self.assertFalse(any("stop" in command or "start" in command or "systemd-run" in command for command in self.commands))

    def test_stopped_session_boots_hidden_on_steam_socket_and_stops_only_owned_unit(self):
        self.assertEqual(self.plugin._uninstall_package("example.app"), 123)
        start = next(command for command in self.commands if "systemd-run" in command)
        stop = next(command for command in self.commands if "--user" in command and "stop" in command)
        unit = next(value.removeprefix("--unit=") for value in start if value.startswith("--unit="))
        self.assertIn("WAYLAND_DISPLAY=gamescope-primary", start)
        self.assertEqual(start[-3:], ["waydroid", "session", "start"])
        self.assertEqual(stop[-2:], ["stop", unit])
        self.assertNotIn(["systemctl", "stop", backend.SERVICE], self.commands)
        self.assertFalse(any("show-full-ui" in command or "launch" in command for command in self.commands))

    def test_service_started_for_removal_is_restored_after_failure(self):
        self.service_active = False
        def fail(package, account_id):
            raise RuntimeError("DELETE_FAILED")
        self.plugin._remove_installed_package = fail
        with self.assertRaisesRegex(RuntimeError, "DELETE_FAILED"):
            self.plugin._uninstall_package("example.app")
        self.assertIn(["systemctl", "stop", backend.SERVICE], self.commands)
        self.assertTrue(any("stop" in command and "--user" in command for command in self.commands))

    def test_cleanup_timeout_preserves_the_original_operation_error(self):
        def run(command, **kwargs):
            if "stop" in command and "--user" in command:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return self.run_command(command, **kwargs)

        self.plugin._run = run
        with patch.object(backend.decky, "logger", create=True) as logger:
            with self.assertRaisesRegex(RuntimeError, "INSTALL_FAILED"):
                with self.plugin._package_session():
                    raise RuntimeError("INSTALL_FAILED")
            logger.warning.assert_called_once()

    def test_slow_unit_status_still_allows_owned_session_cleanup(self):
        def run(command, **kwargs):
            if "show" in command:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            if "stop" in command and "--user" in command and kwargs["timeout"] <= 45:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return self.run_command(command, **kwargs)

        self.plugin._run = run
        self.assertEqual(self.plugin._uninstall_package("example.app"), 123)
        self.assertTrue(any("stop" in command and "--user" in command for command in self.commands))

    def test_service_cleanup_still_runs_when_the_user_bus_is_unavailable(self):
        self.service_active = False

        def run(command, **kwargs):
            if "show" in command:
                raise RuntimeError("Failed to connect to user bus")
            return self.run_command(command, **kwargs)

        self.plugin._run = run
        with patch.object(backend.decky, "logger", create=True):
            with self.assertRaisesRegex(RuntimeError, "WAYDROID_CLEANUP_FAILED"):
                self.plugin._uninstall_package("example.app")
        self.assertIn(["systemctl", "stop", backend.SERVICE], self.commands)

    def test_failed_boot_does_not_attempt_removal(self):
        self.booted = "0"
        self.unit_state = "failed"
        with self.assertRaisesRegex(RuntimeError, "WAYDROID_START_FAILED"):
            self.plugin._uninstall_package("example.app")
        self.assertEqual(self.removed, [])
        self.assertEqual(self.plugin._package_progress, {"operation": "uninstall", "target": "example.app", "stage": "failed"})

    def test_session_that_dies_right_after_starting_is_started_again(self):
        starts = []
        run = self.plugin._run
        def run_with_failed_first_start(command, **kwargs):
            if "systemd-run" in command:
                starts.append(command)
                first = len(starts) == 1
                self.unit_state, self.booted = ("failed", "0") if first else ("active", "1")
            return run(command, **kwargs)
        self.plugin._run = run_with_failed_first_start
        self.plugin._uninstall_package("example.app")
        self.assertEqual(len(starts), 2)
        self.assertEqual(self.removed, ["example.app"])

    def test_progress_tracks_boot_cleanup_and_library_handoff(self):
        stages = []
        original = self.plugin._set_package_progress
        def progress(operation, package, stage):
            stages.append(stage)
            original(operation, package, stage)
        self.plugin._set_package_progress = progress
        self.plugin._uninstall_package("example.app")
        self.assertEqual(stages, ["preparing", "starting", "booting", "cleaning", "library"])

    def test_timed_out_boot_cleans_up_without_removal(self):
        self.service_active = False
        with patch.object(backend.time, "monotonic", side_effect=[0, 181]):
            with self.assertRaisesRegex(RuntimeError, "WAYDROID_START_FAILED"):
                self.plugin._uninstall_package("example.app")
        self.assertEqual(self.removed, [])
        self.assertIn(["systemctl", "stop", backend.SERVICE], self.commands)

    def test_replacement_session_keeps_service_running(self):
        self.service_active = False
        def remove(package, account_id):
            self.unit_state = "inactive"
            self.session_running = True
            return 123
        self.plugin._remove_installed_package = remove
        self.plugin._uninstall_package("example.app")
        self.assertFalse(any("stop" in command for command in self.commands))

    def test_install_boots_android_and_restores_owned_resources_on_success_and_failure(self):
        for result in ("Success", "Failure [INSTALL_FAILED_INVALID_APK]"):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                apk = home / "app.apk"
                with zipfile.ZipFile(apk, "w") as archive:
                    archive.writestr("AndroidManifest.xml", b"manifest")
                temp = home / ".local/share/waydroid/data/local/tmp"
                self.plugin._user = lambda: ("user", 1000, home)
                self.service_active = False
                self.commands.clear()
                def run(command, **kwargs):
                    if "getprop" in command:
                        temp.mkdir(parents=True, exist_ok=True)
                    if command[0] == "lxc-attach":
                        self.assertEqual(command[9], "install-write")
                        self.assertTrue(kwargs["stdin"].read())
                        return "Success: streamed 100 bytes"
                    if command[:4] == ["waydroid", "shell", "--", "pm"]:
                        self.commands.append(command)
                        if command[4] == "list":
                            return "package:example.app"
                        return {"install-create": "Success: created install session [42]", "install-write": "Success: streamed 100 bytes", "install-commit": result, "install-abandon": "Success"}[command[4]]
                    return self.run_command(command, **kwargs)
                self.plugin._run = run
                self.plugin._warm_launcher_icons = lambda *args: None
                self.plugin._commit_package_install = lambda session, *args: run(["waydroid", "shell", "--", "pm", "install-commit", session])
                if result == "Success":
                    with patch("waydroid_manager.state.os.chown", create=True):
                        self.plugin._install_package(str(apk))
                    self.assertEqual(self.plugin._package_progress["stage"], "complete")
                    self.assertEqual(self.plugin._load_state(home)["removableApps"], ["example.app"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "INSTALL_FAILED_INVALID_APK"):
                        self.plugin._install_package(str(apk))
                    self.assertEqual(self.plugin._package_progress["stage"], "failed")
                self.assertEqual(list(temp.glob("waydroid-manager-*")), [])
                self.assertIn(["systemctl", "stop", backend.SERVICE], self.commands)
