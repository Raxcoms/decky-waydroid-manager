import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))
from waydroid_manager.loading import bottom_package, label, language, load_target
from waydroid_manager.state import StateStore


def state(dual=False, bottom=False, companion=None, container_dual=False, container_bottom=False):
    result = StateStore.defaults()
    result["secondScreen"]["container"] = container_dual
    result["bottomScreen"]["container"] = container_bottom
    if dual:
        result["secondScreen"]["apps"]["app"] = True
    if bottom:
        result["bottomScreen"]["apps"]["app"] = True
    if companion:
        result["companions"]["app"] = companion
    return result


class LoadingTests(unittest.TestCase):
    def test_bottom_screen_shows_the_app_that_opens_there(self):
        self.assertEqual(bottom_package(state(), "app"), (False, None))
        self.assertEqual(bottom_package(state(bottom=True), "app"), (True, "app"))
        self.assertEqual(bottom_package(state(dual=True), "app"), (True, None))
        self.assertEqual(bottom_package(state(dual=True, companion="other"), "app"), (True, "other"))
        self.assertEqual(bottom_package(state(dual=True, bottom=True, companion="other"), "app"), (True, "app"))

    def test_container_uses_the_waydroid_visuals(self):
        self.assertEqual(bottom_package(state(), None), (False, None))
        self.assertEqual(bottom_package(state(container_dual=True), None), (True, None))
        self.assertEqual(bottom_package(state(container_bottom=True), None), (True, None))

    @unittest.skipIf(os.name == "nt", "Requires Unix file flags")
    def test_target_uses_the_exported_launcher_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            applications = home / ".local/share/applications"
            applications.mkdir(parents=True)
            icon = home / "icon.png"
            icon.write_bytes(b"png")
            (applications / "waydroid.app.desktop").write_text(
                f"[Desktop Entry]\nName=Example\nIcon={icon}\nExec=waydroid app launch app\n")
            target = load_target(home, home / ".local/share", state(bottom=True), "app")
            self.assertEqual((target.name, target.package, target.icon), ("Example", "app", b"png"))
            self.assertIsNone(load_target(home, home / ".local/share", state(), "app"))
            fallback = load_target(home, home / ".local/share", state(dual=True), "app")
            self.assertEqual((fallback.name, fallback.package, fallback.icon), ("Waydroid", None, None))

    def test_language_follows_steam(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / ".steam").mkdir()
            registry = home / ".steam/registry.vdf"
            registry.write_text('"Registry"\n{\n\t"language"\t\t"brazilian"\n}\n')
            self.assertEqual(language(home), "pt")
            registry.write_text('"language"\t\t"english"')
            self.assertEqual(language(home), "en")

    def test_labels_follow_the_language(self):
        self.assertEqual(label("pt_BR", "opening", "App"), "Iniciando o App")
        self.assertEqual(label("de", "booting", "App"), "Starting Android")
        self.assertEqual(label("en", "unknown", "App"), "Starting Waydroid")


if __name__ == "__main__":
    unittest.main()
