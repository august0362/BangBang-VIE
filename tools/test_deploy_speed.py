"""Bộ nhớ hash và bước chặn "code bị sửa giữa chừng" của lệnh deploy."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy  # noqa: E402
import hash_cache  # noqa: E402

OLD = 1_700_000_000


class HashCacheTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "assets").mkdir()
        self.file = self.root / "assets" / "a.webp"
        self.write(b"one", OLD)

    def write(self, data, mtime):
        self.file.write_bytes(data)
        os.utime(self.file, (mtime, mtime))

    def test_unchanged_file_is_not_read_again(self):
        cache = hash_cache.HashCache(self.root)
        first = cache.sha256(self.file)
        cache.save()
        with mock.patch.object(hash_cache, "read_sha256", side_effect=AssertionError("đọc lại")):
            self.assertEqual(hash_cache.HashCache(self.root).sha256(self.file), first)

    def test_edited_file_is_read_again(self):
        cache = hash_cache.HashCache(self.root)
        cache.sha256(self.file)
        for data, mtime in ((b"two", OLD + 5), (b"longer", OLD + 5)):
            self.write(data, mtime)
            self.assertEqual(cache.sha256(self.file), hash_cache.read_sha256(self.file))

    def test_just_written_file_is_not_remembered(self):
        self.file.write_bytes(b"now")
        cache = hash_cache.HashCache(self.root)
        cache.sha256(self.file)
        self.assertEqual(cache.known, {})

    def test_broken_cache_file_is_ignored(self):
        cache = hash_cache.HashCache(self.root)
        cache.file.parent.mkdir()
        cache.file.write_text("{hỏng", encoding="utf-8")
        self.assertEqual(hash_cache.HashCache(self.root).sha256(self.file), hash_cache.read_sha256(self.file))


class CodeStateTest(unittest.TestCase):
    def test_stops_when_code_changes_midway(self):
        with mock.patch.object(deploy, "code_state", return_value={"HEAD": "1", "a.js": "x"}):
            deploy.ensure_unchanged({"HEAD": "1", "a.js": "x"}, "")
            for before in ({"HEAD": "1", "a.js": "y"}, {"HEAD": "1"}, {"HEAD": "1", "a.js": "x", "b.js": "z"}):
                with self.assertRaises(deploy.Stop):
                    deploy.ensure_unchanged(before, "")

    def test_stops_when_assets_change_midway(self):
        with mock.patch.object(deploy.sync, "local_hashes", return_value={"assets/a": "1"}):
            deploy.ensure_assets_unchanged({"assets/a": "1"})
            for before in ({"assets/a": "2"}, {}, {"assets/a": "1", "assets/b": "1"}):
                with self.assertRaises(deploy.Stop):
                    deploy.ensure_assets_unchanged(before)

    def test_passed_tests_are_reused_only_for_the_same_code(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(deploy, "TESTED", Path(tmp) / "t.json"):
            deploy.remember_tested("k1")
            self.assertTrue(deploy.recently_tested("k1"))
            self.assertFalse(deploy.recently_tested("k2"))
            with mock.patch.object(deploy.time, "time", return_value=deploy.time.time() + deploy.TESTED_SECONDS + 1):
                self.assertFalse(deploy.recently_tested("k1"))


class RemoteHashTest(unittest.TestCase):
    def test_long_file_list_stays_out_of_the_command_line(self):
        paths = [f"assets/html5/assets/custom/zoro/ảnh dài {i:04}.webp" for i in range(3000)]
        reply = "".join(f"{i:064x}  {p}\n" for i, p in enumerate(paths))
        with mock.patch.object(deploy.sync, "ssh", return_value=reply) as ssh:
            got = deploy.sync.remote_hashes(paths)
        self.assertEqual(got, {p: f"{i:064x}" for i, p in enumerate(paths)})
        self.assertLess(len(ssh.call_args.args[0]), 300)
        self.assertEqual(ssh.call_args.kwargs["input_bytes"].decode().split("\0"), paths)


class FileTypeTest(unittest.TestCase):
    def test_cdn_accepts_every_type_art_py_can_produce(self):
        import art
        import build_asset_manifest as manifest
        for suffix in {".webp", ".png", *art.AUDIO}:
            self.assertIn(manifest.MIME[suffix], deploy.r2.ALLOWED_TYPES, suffix)


if __name__ == "__main__":
    unittest.main()
