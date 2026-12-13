import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from native_dependencies import RETRY_DELAYS, archive_digest, download, extract, fetch


class NativeDependencyTests(unittest.TestCase):
    def test_content_verification_ignores_archive_packaging_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(directory) / name for name in ("first.tar.gz", "second.tar.gz")]
            for index, path in enumerate(paths):
                with tarfile.open(path, "w:gz") as archive:
                    entry = tarfile.TarInfo("source.cpp")
                    entry.mtime, entry.uid, entry.size = index, index, 4
                    archive.addfile(entry, io.BytesIO(b"code"))
            self.assertNotEqual(paths[0].read_bytes(), paths[1].read_bytes())
            self.assertEqual(archive_digest(paths[0]), archive_digest(paths[1]))
            entry = {"name": "source", "url": "https://upstream.example/source.tar.gz",
                     "treeSha256": archive_digest(paths[0])}
            with patch("native_dependencies.urllib.request.urlopen", return_value=io.BytesIO(paths[1].read_bytes())):
                self.assertEqual(archive_digest(fetch(entry, Path(directory) / "cache")), entry["treeSha256"])

    def test_download_is_verified_and_cached_by_content(self):
        content = b"pinned upstream input"
        entry = {"name": "source", "url": "https://upstream.example/source.tar.gz",
                 "sha256": hashlib.sha256(content).hexdigest()}
        with tempfile.TemporaryDirectory() as directory:
            with patch("native_dependencies.urllib.request.urlopen", return_value=io.BytesIO(content)) as download:
                cached = fetch(entry, Path(directory))
                self.assertEqual(cached.read_bytes(), content)
                self.assertEqual(fetch(entry, Path(directory)), cached)
                download.assert_called_once()
            cached.write_bytes(b"changed")
            with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                fetch(entry, Path(directory))

    @staticmethod
    def http_error(code):
        return urllib.error.HTTPError("https://upstream.example/source.tar.gz", code, "error", {}, None)

    def test_temporary_server_errors_are_retried(self):
        sleep = Mock()
        responses = [self.http_error(503), urllib.error.URLError("reset"), io.BytesIO(b"source")]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "source.part"
            with patch("native_dependencies.urllib.request.urlopen", side_effect=responses):
                download("https://upstream.example/source.tar.gz", target, sleep)
            self.assertEqual(target.read_bytes(), b"source")
        self.assertEqual([call.args[0] for call in sleep.call_args_list], list(RETRY_DELAYS[:2]))

    def test_permanent_errors_and_exhausted_retries_fail(self):
        for errors, attempts in (([self.http_error(404)], 1), ([self.http_error(503)] * (len(RETRY_DELAYS) + 1), len(RETRY_DELAYS) + 1)):
            with self.subTest(attempts=attempts), tempfile.TemporaryDirectory() as directory:
                with patch("native_dependencies.urllib.request.urlopen", side_effect=errors) as request:
                    with self.assertRaises(urllib.error.HTTPError):
                        download("https://upstream.example/source.tar.gz", Path(directory) / "source.part", Mock())
                self.assertEqual(request.call_count, attempts)

    def test_failed_download_never_becomes_a_cache_entry(self):
        entry = {"name": "source", "url": "https://upstream.example/source.tar.gz", "sha256": "0" * 64}
        with tempfile.TemporaryDirectory() as directory:
            with patch("native_dependencies.urllib.request.urlopen", return_value=io.BytesIO(b"incorrect")):
                with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                    fetch(entry, Path(directory))
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_unsafe_archive_cannot_write_outside_its_staging_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "source.tar.gz"
            with tarfile.open(archive, "w:gz") as output:
                entry = tarfile.TarInfo("../outside")
                entry.size = 3
                output.addfile(entry, io.BytesIO(b"bad"))
            with self.assertRaisesRegex(RuntimeError, "Unsafe"):
                extract(archive, root / "source")
            self.assertFalse((root / "outside").exists())
            self.assertFalse((root / "source").exists())

    def test_explicit_source_exclusions_do_not_extract_external_formatter_links(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "source.tar.gz"
            with tarfile.open(archive, "w:gz") as output:
                link = tarfile.TarInfo("project/.clang-format")
                link.type, link.linkname = tarfile.SYMTYPE, "../../external"
                output.addfile(link)
                entry = tarfile.TarInfo("project/source.cpp")
                entry.size = 4
                output.addfile(entry, io.BytesIO(b"code"))
            extract(archive, root / "source", strip_root=True, exclude=(".clang-format",))
            self.assertEqual((root / "source/source.cpp").read_bytes(), b"code")
            self.assertFalse((root / "source/.clang-format").exists())
