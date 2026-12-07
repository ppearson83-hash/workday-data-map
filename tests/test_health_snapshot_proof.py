"""Synthetic checks for the TH-011 read-only verification step."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from health.snapshot_proof import checkpoints

CLI = Path(__file__).resolve().parents[1] / "health" / "snapshot_proof.py"


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.paths = [self.root / f"run-{i}.json" for i in range(1, 4)]
        for path in self.paths:
            document = {
                "snapshot": {"run_id": path.stem, "results": {
                    "HC-C-001": {"status": "green", "query_hash": "abc"},
                }},
                "score": {"score": 700},
            }
            path.write_text(json.dumps(document), encoding="utf-8")
        self.expected = [digest for _, digest in checkpoints(self.paths)]

    def test_accepts_reformatted_json_without_changing_the_proof(self):
        first = self.paths[0]
        original = json.loads(first.read_text(encoding="utf-8"))
        first.write_text(json.dumps(original, sort_keys=True, indent=2), encoding="utf-8")
        self.assertEqual([digest for _, digest in checkpoints(self.paths, self.expected)], self.expected)

    def test_reports_first_result_or_evidence_change(self):
        target = self.paths[1]
        original = target.read_text(encoding="utf-8")
        for key, value in (("status", "red"), ("query_hash", "changed")):
            with self.subTest(key=key):
                document = json.loads(original)
                document["snapshot"]["results"]["HC-C-001"][key] = value
                target.write_text(json.dumps(document), encoding="utf-8")
                runs = checkpoints(self.paths, self.expected)
                self.assertEqual(next(runs), ("run-1", self.expected[0]))
                with self.assertRaisesRegex(ValueError, r"run-2: checkpoint mismatch"):
                    next(runs)

    def test_detects_score_change_and_changed_order(self):
        target = self.paths[0]
        document = json.loads(target.read_text(encoding="utf-8"))
        document["score"]["score"] = 701
        target.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"run-1: checkpoint mismatch"):
            list(checkpoints(self.paths, self.expected))
        with self.assertRaisesRegex(ValueError, r"run-3: checkpoint mismatch"):
            list(checkpoints(self.paths[::-1], self.expected))

    def test_refuses_incomplete_proofs_and_duplicate_keys_or_runs(self):
        with self.assertRaisesRegex(ValueError, "one lowercase SHA-256"):
            list(checkpoints(self.paths[:-1], self.expected))
        with self.assertRaisesRegex(ValueError, "repeated run id"):
            list(checkpoints([self.paths[0], self.paths[0]]))
        first = self.paths[0]
        duplicate = first.read_text(encoding="utf-8").replace('"score": 700', '"score": 701, "score": 700')
        first.write_text(duplicate, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "snapshot 1: cannot hash snapshot"):
            list(checkpoints(self.paths))

    def test_cli_verifies_without_writing_or_printing_snapshot_contents(self):
        original = {file: file.read_bytes() for file in self.paths}
        args = [sys.executable, str(CLI), *map(str, self.paths)]
        for digest in self.expected:
            args.extend(("--expect", digest))
        result = subprocess.run(args, cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(),
                         [f"{p.stem} {d}" for p, d in zip(self.paths, self.expected)])
        self.assertEqual(result.stderr, "")
        self.assertEqual({file: file.read_bytes() for file in self.root.iterdir()}, original)

        wrong = ["0" * 64 if arg == self.expected[1] else arg for arg in args]
        result = subprocess.run(wrong, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "snapshot proof: run-2: checkpoint mismatch\n")


if __name__ == "__main__":
    unittest.main()
