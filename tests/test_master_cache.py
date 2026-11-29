import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pingpong_contest_log import MasterLog, utc


class MasterCacheTests(unittest.TestCase):
    def test_switch_marker_survives_temporary_windows_replace_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "session.json"
            now = utc("2026-11-28 11:00")
            old = [str(Path(folder) / "old.s3db"), 42, "1", "CQWWCW", now, utc("2026-11-28")]
            cache.write_text(json.dumps(old), encoding="utf-8")
            master = MasterLog(folder, cache)
            selected = ("new.s3db", "2", "OTHER")
            with patch.object(Path, "replace", side_effect=PermissionError):
                master.read(selected, True, now)
                self.assertIn("session file unavailable", master.detail)
                self.assertEqual(master.saved, ["switched", now])
                self.assertEqual(json.loads(cache.read_text()), old)
            master.read(selected, True, now + 2)
            self.assertNotIn("session file unavailable", master.detail)
            self.assertEqual(MasterLog(folder, cache).saved, ["switched", now])

    def test_malformed_session_is_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "session.json"
            for body in ("[" * 2000 + "]" * 2000, '["switched",-1]',
                         '["relative.s3db",12,"3","CQWWCW",1,1]'):
                with self.subTest(body=body[:50]):
                    cache.write_text(body, encoding="utf-8")
                    self.assertIsNone(MasterLog(folder, cache).saved)
