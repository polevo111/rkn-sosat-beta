import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path

import main


class SafeExtractTests(unittest.TestCase):
    def test_extracts_expected_root(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            archive = base / "ok.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("root/bin/winws2.exe", b"not-executed")
                z.writestr("root/readme.txt", "ok")
            root = main.safe_extract_zip(archive, base / "out")
            self.assertEqual(root.name, "root")
            self.assertEqual((root / "readme.txt").read_text(), "ok")

    def test_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            archive = base / "bad.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("root/../../escaped.txt", "bad")
            with self.assertRaises(ValueError):
                main.safe_extract_zip(archive, base / "out")
            self.assertFalse((base / "escaped.txt").exists())

    def test_pinned_release_digest_shape(self):
        for digest in (main.ENGINE_SHA256, main.TG_PROXY_SHA256):
            self.assertEqual(len(digest), 64)
            self.assertTrue(all(c in "0123456789abcdef" for c in digest))

    def test_autopicker_probes_services_and_guards_process_stops(self):
        script = Path(main.__file__).with_name("auto_select_engine.ps1").read_text(encoding="utf-8-sig").lower()
        self.assertIn("discord.com/api/v10/gateway", script)
        self.assertIn("www.youtube.com/generate_204", script)
        self.assertIn("redirector.googlevideo.com", script)
        self.assertIn("executablepath", script)
        self.assertIn("status='fallback'", script)
        self.assertIn("$fallbackstrategy", script)
        self.assertNotIn("Обход оставлен выключенным", script)
        self.assertIn("следующий профиль не запускается", script)
        self.assertNotIn("taskkill", script)

    def test_powershell_utf8_bom_status_is_readable(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            status = Path(td) / "running.json"
            status.write_bytes(bytes.fromhex("efbbbf") + b'{"status":"running"}')
            self.assertEqual(json.loads(status.read_text(encoding="utf-8-sig"))["status"], "running")

    def test_2048_merges_equal_tiles_once(self):
        row, points = main.App._collapse_2048([2, 2, 2, 2])
        self.assertEqual(row, [4, 4, 0, 0])
        self.assertEqual(points, 8)

    def test_2048_does_not_merge_a_new_tile_twice(self):
        row, points = main.App._collapse_2048([2, 2, 4, 0])
        self.assertEqual(row, [4, 4, 0, 0])
        self.assertEqual(points, 4)

    def test_profile_labels_are_localized(self):
        self.assertEqual(main.App._profile_label("general.bat", 1), "Основной · универсальный")
        self.assertEqual(main.App._profile_label("general (ALT12).bat", 2), "Альтернативный профиль №12")
        self.assertEqual(main.App._profile_label("general (FAKE TLS AUTO ALT4).bat", 3), "Автонастройка TLS №4")


if __name__ == "__main__":
    unittest.main()
