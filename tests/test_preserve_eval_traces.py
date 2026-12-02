"""Artifact contracts; filesystem fixtures only, no network or model calls."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "ci/preserve_eval_traces.py"
if not MODULE.exists():  # Local preparation layout; deployed tests use repo/ci.
    MODULE = ROOT / "bootstrap/publication/ci/preserve_eval_traces.py"
SPEC = importlib.util.spec_from_file_location("preserve_eval_traces", MODULE)
HELPER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HELPER)
DUMMY_KEY = "fixture-provider-credential-abcdef012345"


class PreserveTracesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.ci = self.root / "reports/ci"
        self.ci.mkdir(parents=True)
        self.report = self.ci / "report.json"
        self.original = b'{"passed":35,"failed":2,"exit_code":1}\n'
        self.report.write_bytes(self.original)

    def trace(self, name="run/ORD-001.json", value=None):
        path = self.root / "reports/traces" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(value or {"answer": "Complete answer " + "x" * 500,
                                   "tool_calls": ["get_account", "check_limits", "get_account"]},
                         ensure_ascii=False, indent=2).encode() + b"\n"
        path.write_bytes(raw)
        return path, raw

    def assert_no_trace_output(self):
        self.assertFalse((self.ci / "traces").exists())
        self.assertFalse((self.ci / "trace-manifest.json").exists())
        self.assertEqual(self.report.read_bytes(), self.original)
        self.assertFalse(list(self.ci.glob(".trace-stage-*")))

    def test_complete_bytes_hashes_and_red_report_are_preserved(self):
        source, raw = self.trace()
        with mock.patch.dict(os.environ, {}, clear=True):
            receipt = HELPER.preserve(self.root)
        self.assertGreater(len(json.loads(raw)["answer"]), 300)
        self.assertEqual((self.ci / "traces/run/ORD-001.json").read_bytes(), raw)
        self.assertEqual(source.read_bytes(), raw)
        self.assertEqual(self.report.read_bytes(), self.original)
        self.assertEqual(receipt["files"], [{"path": "run/ORD-001.json", "bytes": len(raw),
                         "sha256": hashlib.sha256(raw).hexdigest()}])
        self.assertEqual(json.loads((self.ci / "trace-manifest.json").read_text()), receipt)
        with self.assertRaises(ValueError):
            HELPER.preserve(self.root)

    def test_missing_trace_directory_is_explicit_zero_not_a_fake_report(self):
        receipt = HELPER.preserve(self.root)
        self.assertFalse(receipt["source_present"])
        self.assertEqual(receipt["file_count"], 0)
        self.assertEqual(receipt["files"], [])
        self.assertEqual(self.report.read_bytes(), self.original)

    def test_credential_in_trace_or_existing_report_blocks_all_trace_writes(self):
        self.trace("first-safe.json")
        unsafe, _ = self.trace("last-unsafe.json", {"answer": DUMMY_KEY})
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": DUMMY_KEY}, clear=True):
            with self.assertRaises(ValueError):
                HELPER.preserve(self.root)
        self.assert_no_trace_output()
        unsafe.write_text('{"answer":"safe"}')
        self.report.write_text(json.dumps({"answer": DUMMY_KEY}))
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": DUMMY_KEY}, clear=True):
            with self.assertRaises(ValueError):
                HELPER.preserve(self.root)
        self.assertFalse((self.ci / "traces").exists())
        self.assertEqual(json.loads(self.report.read_text())["answer"], DUMMY_KEY)
        self.report.write_bytes(self.original)
        unsafe.write_text('{"answer":"sk-or-v1-fixture-only"}')
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                HELPER.preserve(self.root)
        self.assert_no_trace_output()

    def test_symlink_or_oversized_input_fails_before_any_trace_write(self):
        self.trace()
        outside = self.root / "external.json"
        outside.write_text('{"answer":"outside"}')
        link = self.root / "reports/traces/alias.json"
        link.symlink_to(outside)
        with self.assertRaises(ValueError):
            HELPER.preserve(self.root)
        self.assert_no_trace_output()
        link.unlink()
        oversized = self.root / "reports/traces/oversized.json"
        oversized.write_bytes(b"x" * 200)
        with mock.patch.object(HELPER, "MAX_FILE_BYTES", 100):
            with self.assertRaises(ValueError):
                HELPER.preserve(self.root)
        self.assert_no_trace_output()

    def test_malformed_trace_or_credential_filename_is_not_published(self):
        path, _ = self.trace()
        path.write_bytes(b"{not-json")
        with self.assertRaises(ValueError):
            HELPER.preserve(self.root)
        self.assert_no_trace_output()
        path.unlink()
        self.trace("sk-or-v1-fixture-only.json")
        with self.assertRaises(ValueError):
            HELPER.preserve(self.root)
        self.assert_no_trace_output()


if __name__ == "__main__":
    unittest.main()
