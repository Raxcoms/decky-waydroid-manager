from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from waydroid_manager.codec_manifest import MANIFEST, SERVICE, codec_files
from waydroid_manager.vintf_manifest import strip

MANIFEST_XML = """<manifest version="1.0" type="device">
    <hal format="hidl"><name>android.hardware.media.omx</name><version>1.0</version></hal>
    <hal format="hidl"><name>android.hardware.cas</name><version>1.2</version></hal>
</manifest>"""


class CodecManifestTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.config = self.root / "config"
        self.config.mkdir()
        (self.config / "waydroid.cfg").write_text("[waydroid]\nimages_path=/images\n")
        (self.root / "work").mkdir()
        self.addCleanup(self.directory.cleanup)

    def files(self, manifest=MANIFEST_XML, services=()):
        def run(command, **kwargs):
            request = command[2].split(" ")
            path, target = request[1], Path(request[2])
            if path.endswith(SERVICE) and path in services:
                target.write_text("service")
            elif path == "/etc/vintf/manifest.xml" and manifest is not None:
                target.write_text(manifest)
            return ""
        return codec_files(self.config, self.root / "work", run)

    def test_strip_removes_only_the_omx_hal(self):
        root = ET.fromstring(strip(self.write(MANIFEST_XML)))
        self.assertEqual([hal.findtext("name") for hal in root.findall("hal")], ["android.hardware.cas"])

    def test_strip_reports_manifests_without_omx(self):
        self.assertEqual(strip(self.write('<manifest version="1.0"><hal><name>a.b</name></hal></manifest>')), b"")

    def test_missing_service_stages_the_patched_manifest(self):
        files = self.files()
        self.assertEqual(list(files), [MANIFEST])
        self.assertNotIn(b"media.omx", files[MANIFEST].read_bytes())

    def test_shipped_service_keeps_the_image_manifest(self):
        for path in (f"/bin/hw/{SERVICE}", f"/system/bin/hw/{SERVICE}"):
            with self.subTest(path=path):
                self.assertEqual(self.files(services=(path,)), {})

    def test_missing_or_unrelated_manifest_is_left_alone(self):
        self.assertEqual(self.files(manifest=None), {})
        self.assertEqual(self.files(manifest='<manifest version="1.0"></manifest>'), {})

    def test_invalid_manifest_does_not_block_launch(self):
        with self.assertLogs("waydroid_manager.codec_manifest", "WARNING"):
            self.assertEqual(self.files(manifest="not xml"), {})

    def test_missing_waydroid_config_does_not_block_launch(self):
        (self.config / "waydroid.cfg").unlink()
        with self.assertLogs("waydroid_manager.codec_manifest", "WARNING"):
            self.assertEqual(self.files(), {})

    def write(self, content):
        path = self.root / "manifest.xml"
        path.write_text(content)
        return path


if __name__ == "__main__":
    unittest.main()
