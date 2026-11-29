import json
from pathlib import Path, PureWindowsPath
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from wind_map.store import Store
from wind_map_helpers import seed


class WindMapHandoffTest(unittest.TestCase):
    def run_cli(self, *args):
        result = subprocess.run(
            [sys.executable, "-m", "wind_map", *map(str, args)],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            encoding="utf-8",
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_restored_runtime_can_resume_review_and_tracking(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            runtime = root / "runtime"
            bundle = root / "backup"
            restored = root / "restored"
            self.run_cli("--runtime", runtime, "init")
            with Store(runtime) as store:
                document_id, _ = seed(store, approved=False)
                document = store.document(document_id)
                digest = document["sha256"]
                self.assertEqual(document["asset"], f"originals/{digest[:2]}/{digest}")
                # Simulate metadata written by a pre-handoff Windows runtime.
                document["asset"] = str(PureWindowsPath(document["asset"]))
                store.db.execute("UPDATE documents SET data = ? WHERE id = ?",
                                 (json.dumps(document), document_id))

            original = self.run_cli("--runtime", runtime, "status")
            self.assertEqual(original["counts"], {"documents": 1, "projects": 1, "permits": 1, "events": 1})
            self.assertTrue(original["publication_blocks"])
            self.run_cli("--runtime", runtime, "backup-bundle", bundle)
            self.run_cli("restore-bundle", bundle, restored)

            worklist_path = restored / "operator" / "worklist.json"
            worklist = self.run_cli("--runtime", restored, "review-worklist", worklist_path)
            self.assertEqual(worklist["reviewed_pages"], 0)
            self.assertEqual(worklist["pending_pages"], 1)
            self.assertEqual(json.loads(worklist_path.read_bytes())["source_checks"], [
                {"document_id": document_id, "hash_valid": True},
            ])

            tracking_path = restored / "operator" / "tracking"
            self.run_cli("--runtime", restored, "export-tracking", tracking_path)
            tracking = json.loads((tracking_path / "tracking.json").read_bytes())
            self.assertEqual([record["project"]["id"] for record in tracking["records"]], ["siru"])
            self.assertTrue((tracking_path / "tracking.html").is_file())
            self.assertEqual(self.run_cli("--runtime", restored, "status"), original)


if __name__ == "__main__":
    unittest.main()
