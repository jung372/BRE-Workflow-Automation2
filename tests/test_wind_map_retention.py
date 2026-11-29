from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
import unittest

from wind_map.backup import backup_bundle, checksum, restore_bundle, verify_bundle
from wind_map.retention import DB, MARKER, Snapshot, choose_backups, maintain
from wind_map.store import Store


NOW = datetime(2026, 11, 29, 9, tzinfo=timezone.utc)


class WindMapRetentionTest(unittest.TestCase):
    def test_keep_calendar_points_pins_and_last_copy_of_source(self):
        unique = "originals/aa/" + "a" * 64
        snapshots = [
            Snapshot(Path(f"daily-{day}"), {}, NOW - timedelta(days=day))
            for day in range(13)
        ]
        snapshots.extend([
            Snapshot(Path("pinned"), {}, NOW - timedelta(days=9, hours=1), True),
            Snapshot(Path("unique"), {unique: None}, NOW - timedelta(days=9, hours=2)),
            Snapshot(Path("redundant"), {}, NOW - timedelta(days=9, hours=3)),
        ])
        kept = choose_backups(snapshots, NOW)
        self.assertTrue({Path(f"daily-{day}") for day in range(7)} <= kept)
        self.assertIn(Path("pinned"), kept)
        self.assertIn(Path("unique"), kept)
        self.assertNotIn(Path("redundant"), kept)

    def test_restore_and_retire_only_verified_old_private_copies(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            runtime = base / "wind-map"
            (runtime / "operator/batches").mkdir(parents=True)
            work = base / ".wind-map-work"
            work.mkdir()
            backups = base / "backups"
            backups.mkdir()
            old = backups / "wind-map-reviewed-20261120-older"
            retained = backups / "wind-map-reviewed-20261120-newer"
            with Store(runtime) as store:
                store.register_document(b"fixture", {
                    "source_key": "fixture", "agency": "Test", "title": "Test",
                    "url": "https://example.org/fixture", "checked_at": NOW.isoformat(),
                    "visibility": "restricted", "format": "txt",
                })
                store.register_document(b"second fixture", {
                    "source_key": "second", "agency": "Test", "title": "Second",
                    "url": "https://example.org/second", "checked_at": NOW.isoformat(),
                    "visibility": "restricted", "format": "txt",
                })
                for snapshot, hour in [(old, 1), (retained, 2)]:
                    backup_bundle(store, snapshot)
                    path = snapshot / "complete.json"
                    manifest = json.loads(path.read_bytes())
                    manifest["created_at"] = f"2026-11-20T0{hour}:00:00+09:00"
                    path.write_text(json.dumps(manifest), encoding="utf-8")
            before = checksum(runtime / DB)
            review = work / "review-confirmed" / "validation-runtime"
            pinned = work / "review-pinned" / "validation-runtime"
            recent = work / "review-recent" / "validation-runtime"
            corrupt = work / "review-corrupt" / "validation-runtime"
            edited = work / "review-edited" / "validation-runtime"
            for path in (review, pinned, recent, corrupt, edited):
                restore_bundle(retained, path)
            with closing(sqlite3.connect(edited / DB)) as connection:
                connection.execute("CREATE TABLE local_review (finding TEXT)")
            (review / "operator").mkdir()
            (review / "operator/evidence.json").write_text("{}", encoding="utf-8")
            (pinned.parent / ".retain").touch()
            original = next((corrupt / "originals").glob("*/*"))
            original.write_bytes(b"x" * original.stat().st_size)
            stamp = (NOW - timedelta(days=4)).timestamp()
            for path in (review, pinned, corrupt, edited):
                for file in [path.parent, path, *path.rglob("*")]:
                    os.utime(file, (stamp, stamp))
            later = (NOW + timedelta(days=1)).timestamp()
            os.utime(recent, (later, later))
            plan = maintain(runtime, work, now=NOW)
            self.assertEqual(plan["eligible"]["backup"]["snapshots"], 1)
            self.assertTrue(old.exists())
            self.assertFalse((base / "wind-map-maintenance").exists())
            result = maintain(runtime, work, apply=True, now=NOW)
            self.assertTrue(verify_bundle(Path(result["restored"])))
            self.assertEqual(result["retired"]["backup"]["snapshots"], 1)
            self.assertFalse(old.exists())
            self.assertTrue(retained.exists())
            self.assertFalse((review / DB).exists(), result["skipped"])
            self.assertTrue((review / "operator/evidence.json").exists())
            self.assertEqual(json.loads((review / MARKER).read_bytes())["status"], "complete")
            for path in (pinned, recent, corrupt, edited):
                self.assertTrue((path / DB).exists())
            self.assertIn("review database has no byte-identical retained backup",
                          {item["reason"] for item in result["skipped"]})
            self.assertEqual(checksum(runtime / DB), before)
            again = maintain(runtime, work, apply=True, now=NOW)
            self.assertEqual(again["retired"]["review"]["snapshots"], 0)


if __name__ == "__main__":
    unittest.main()
