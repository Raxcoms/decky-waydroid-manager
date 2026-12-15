import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))
from waydroid_manager.loading import label, language, load_target, uses_bottom_screen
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
    def test_bottom_screen_is_used_by_bottom_and_dual_modes(self):
        self.assertFalse(uses_bottom_screen(state(), "app"))
        self.assertTrue(uses_bottom_screen(state(bottom=True), "app"))
        self.assertTrue(uses_bottom_screen(state(dual=True), "app"))
        self.assertFalse(uses_bottom_screen(state(), None))
        self.assertTrue(uses_bottom_screen(state(container_dual=True), None))
        self.assertTrue(uses_bottom_screen(state(container_bottom=True), None))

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
            self.assertIsNone(target.companion)
            (applications / "waydroid.other.desktop").write_text(
                f"[Desktop Entry]\nName=Partner\nIcon={icon}\nExec=waydroid app launch other\n")
            dual = load_target(home, home / ".local/share", state(dual=True, companion="other"), "app")
            self.assertEqual((dual.name, dual.package, dual.companion), ("Example", "app", "Partner"))
            container = load_target(home, home / ".local/share", state(container_dual=True), None)
            self.assertEqual((container.name, container.package, container.icon), ("Waydroid", None, None))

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
