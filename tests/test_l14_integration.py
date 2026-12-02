"""Offline fixtures only; no real cohort proposals or provider calls."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT  # Frozen baseline agent and scorer are included in this repository.
TEST_TEMP = ROOT / "test-temp"
TEST_TEMP.mkdir(exist_ok=True)

def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "ci" / (name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value

guard = module("l14_guard")
compute = module("l14_compute")
publish = module("l14_publish_comment")
scorer = module("l14_score")

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL).decode().strip()

class Fixtures(unittest.TestCase):
    def setUp(self):
        (ROOT / "test-temp").mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "test-temp")
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        git(self.repo, "init")
        git(self.repo, "config", "user.name", "Offline fixture")
        git(self.repo, "config", "user.email", "fixture@example.invalid")
        self.rows = []
        for i in range(1, 7):
            bid = "B" + str(i)
            rel = "evals/healer/red_builds/" + bid + "/report.json"
            path = self.repo / rel
            path.parent.mkdir(parents=True)
            report = {"prompt_version": "fixture", "set_hash": "fixture" + str(i), "profile": "fixture",
                      "judge_model": "not-used", "rubric_version": "fixture", "elapsed": 0.1,
                      "exit_code": 1, "failed": 1, "cases": [{"id": "T" + str(i), "passed": False}]}
            path.write_text(json.dumps(report))
            self.rows.append({"build_id": bid, "case_id": "T" + str(i), "report": rel,
                              "set_hash": report["set_hash"], "prompt_version": "fixture",
                              "label": "environment", "correct_action": "rerun",
                              "labeled_on": "2026-12-01",
                              "human_reason": "SENTINEL_PRIVATE_REASON",
                              "label_source": "SENTINEL_PRIVATE_SOURCE",
                              "evidence": {"observed": "fixture", "label": "SENTINEL_NESTED_LABEL"}})
        self.labels = self.repo / "evals/healer/red_builds.jsonl"
        self.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Offline fixture labels")
        self.pin = git(self.repo, "rev-parse", "HEAD")
        self.bundle = self.base / "bundle"
    def tearDown(self):
        self.temp.cleanup()
    def prepare(self):
        return guard.prepare(self.repo, KIT / "evals/agent/triage.py", self.bundle, self.pin)

    def test_prepare_strips_groundtruth_recursively(self):
        receipt = self.prepare()
        raw = (self.bundle / "builds.unlabeled.jsonl").read_text()
        self.assertNotIn("SENTINEL", raw)
        self.assertTrue(compute.no_labels([json.loads(l) for l in raw.splitlines()]))
        self.assertEqual(len(receipt["build_ids"]), 6)
        self.assertFalse((self.bundle / "evals/healer/red_builds.jsonl").exists())

    def test_missing_sixth_label_stops_before_prepare(self):
        self.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows[:5]))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Incomplete fixture")
        with self.assertRaises(ValueError):
            guard.prepare(self.repo, KIT / "evals/agent/triage.py", self.bundle,
                          git(self.repo, "rev-parse", "HEAD"))
        self.assertFalse(self.bundle.exists())

    def test_changed_report_stops_before_model_bundle(self):
        (self.repo / self.rows[0]["report"]).write_text("{}")
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.bundle.exists())

    def test_legacy_trace_is_sealed_and_post_seal_change_rejected(self):
        trace_rel = "evals/healer/red_builds/B1/trace.json"
        trace = self.repo / trace_rel
        trace.write_text('{"tool_calls":[{"name":"original_fixture_tool"}]}')
        report_path = self.repo / self.rows[0]["report"]
        report = json.loads(report_path.read_text())
        report["cases"][0]["trace_file"] = trace_rel
        report_path.write_text(json.dumps(report))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Seal synthetic legacy trace")
        self.pin = git(self.repo, "rev-parse", "HEAD")
        receipt = self.prepare()
        self.assertEqual(receipt["traces"][trace_rel], guard.digest(trace.read_bytes()))
        trace.write_text('{"tool_calls":[{"name":"post_seal_tamper"}]}')
        with self.assertRaisesRegex(ValueError, "Trace bytes differ"):
            guard.validate(self.repo, self.pin)

    def test_proposal_before_label_pin_is_rejected(self):
        p = self.repo / "evals/healer/proposals/FIXTURE.txt"
        p.parent.mkdir(parents=True)
        p.write_text("fixture, not an actual proposal")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-m", "Invalid fixture order")
        with self.assertRaises(ValueError):
            guard.validate(self.repo, git(self.repo, "rev-parse", "HEAD"))

    def test_non_ancestor_label_pin_and_placeholder_fail(self):
        with self.assertRaises(ValueError):
            guard.validate(self.repo, "__UNSET__")
        with mock.patch.object(guard, "git", side_effect=subprocess.CalledProcessError(1, "git")):
            with self.assertRaises(subprocess.CalledProcessError):
                guard.validate(self.repo, "0" * 40)

    def test_no_key_or_existing_attempt_never_imports_agent(self):
        self.prepare()
        out = self.base / "attempt"
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            compute.load_agent(self.bundle, out)
        self.assertFalse(out.exists())
        out.mkdir()
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "FIXTURE"}, clear=True):
            with self.assertRaises(ValueError):
                compute.load_agent(self.bundle, out)

    def test_duplicate_report_samples_rejected(self):
        raw = (self.repo / self.rows[0]["report"]).read_bytes()
        for row in self.rows:
            (self.repo / row["report"]).write_bytes(raw)
            row["set_hash"] = "fixture1"
        self.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
        git(self.repo, "add", "."); git(self.repo, "commit", "-m", "Duplicate fixtures")
        with self.assertRaises(ValueError):
            guard.validate(self.repo, git(self.repo, "rev-parse", "HEAD"))

    def test_path_escape_rejected(self):
        self.rows[0]["report"] = "../outside.json"
        self.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
        git(self.repo, "add", "."); git(self.repo, "commit", "-m", "Escaping fixture")
        with self.assertRaises(ValueError):
            guard.validate(self.repo, git(self.repo, "rev-parse", "HEAD"))

    def test_empty_autonomous_denominator_is_not_fabricated_zero(self):
        out = self.base / "score"; out.mkdir()
        tri = [{"build_id": r["build_id"], "agent_hypothesis": "environment",
                "agent_action": "rerun"} for r in self.rows]
        heal = [{"build_id": r["build_id"], "proposal": {
            "needs_human": True, "blocked_by_boundary": False, "touches_surface": "system"}}
            for r in self.rows]
        (out / "triage.unlabeled.json").write_text(json.dumps(tri))
        (out / "heal.unlabeled.json").write_text(json.dumps(heal))
        value = scorer.score(self.repo, out, self.pin, KIT / "scripts/heal_report.py")
        self.assertIsNone(value["false_heal_rate_auto"]["pct"])
        self.assertIsNone(value["false_heal_rate_auto"]["ci"])
        self.assertTrue(value["requires_manual_diff_surface_review"])

class FakeResponse:
    status = 200
    def __init__(self, content):
        self.raw = json.dumps({"choices": [{"message": {"content": content}}],
                               "model": compute.MODEL,
                               "usage": {"prompt_tokens": 1, "completion_tokens": 2,
                                         "secret": "IGNORED_FIXTURE_FIELD"}}).encode()
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def read(self, *args): return self.raw

class ReviewContextTests(unittest.TestCase):
    def test_multiline_pr_body_stays_literal_data(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "test-temp") as folder:
            out = Path(folder)
            report = out / "report.json"
            report.write_text(json.dumps({
                "prompt_version": "offline", "set_hash": "fixture", "profile": "clean",
                "judge_model": "not-used", "rubric_version": "fixture", "elapsed": 0,
                "cases": [{"id": "OFFLINE-1", "passed": False}]}))
            body = "A quoted PR body: \"text\"\n$(not-a-command) and `literal backticks`"
            agent = mock.Mock()
            agent.cmd_review.side_effect = lambda args: Path(args.out).write_text("Offline fixture comment\n")
            with mock.patch.dict(os.environ, {"PR_BODY": body}, clear=True):
                compute.review(agent, mock.Mock(), report, out,
                    "https://github.com/Leed131/paypilot-dz12/actions/runs/123", "123")
            args = agent.cmd_review.call_args.args[0]
            self.assertEqual(args.pr_context, body)
            self.assertEqual((out / "review.raw.md").read_text(), "Offline fixture comment\n")
            self.assertEqual(json.loads((out / "review-input.json").read_text())["first_failed_case"], "OFFLINE-1")

class ObserverTests(unittest.TestCase):
    def test_real_retry_logic_is_counted_without_real_network(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "test-temp") as folder:
            out = Path(folder)
            spec = importlib.util.spec_from_file_location("baseline_fixture", KIT / "evals/agent/triage.py")
            agent = importlib.util.module_from_spec(spec); spec.loader.exec_module(agent)
            fake = mock.Mock()
            fake.open.side_effect = [FakeResponse(""), FakeResponse('{"ok": true}')]
            observer = compute.Observer(fake, out); agent._opener = observer
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "FIXTURE_KEY",
                                              "TRIAGE_MODEL": compute.MODEL}, clear=True):
                with mock.patch.object(agent.time, "sleep"):
                    raw, model = agent._ask(agent.SYSTEM_TRIAGE, '{"build_id":"T0"}')
            self.assertEqual(fake.open.call_count, 2)
            records = json.loads((out / "provider-attempts.json").read_text())
            self.assertEqual(len(records), 2)
            self.assertNotIn("FIXTURE_KEY", json.dumps(records))
            self.assertNotIn("messages", json.dumps(records))
            self.assertEqual(model, compute.MODEL)

    def test_endpoint_and_label_leaks_fail_before_network(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "test-temp") as folder:
            fake = mock.Mock()
            observer = compute.Observer(fake, Path(folder))
            for endpoint, content in [("https://example.invalid", '{"x":1}'),
                                      (compute.ENDPOINT, '{"label":"SENTINEL"}')]:
                request = urllib.request.Request(endpoint, data=json.dumps({
                    "model":compute.MODEL, "messages":[{"content":content}]}).encode())
                with self.assertRaises(ValueError):
                    observer.open(request)
            fake.open.assert_not_called()

class CredentialBoundaryTests(unittest.TestCase):
    def test_request_or_response_credential_is_never_exported(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "test-temp") as folder:
            out = Path(folder)
            fake = mock.Mock()
            observer = compute.Observer(fake, out)
            request = urllib.request.Request(compute.ENDPOINT, data=json.dumps({
                "model": compute.MODEL, "messages":[{"content": '{"detail":"FIXTURE_KEY"}'}]}).encode())
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY":"FIXTURE_KEY"}, clear=True):
                with self.assertRaises(ValueError):
                    observer.open(request)
                fake.open.assert_not_called()
                event = {"_start": compute.time.monotonic(), "status":"intent"}
                response = compute.ObservedResponse(FakeResponse("FIXTURE_KEY"), event, lambda _: None)
                with self.assertRaises(ValueError):
                    response.read()
            self.assertFalse((out / "provider-attempts.json").exists())

class PublisherTests(unittest.TestCase):
    def test_model_markdown_is_inert_and_bounded(self):
        raw = ("@someone\n" + chr(96)*3 + "\n<img src='https://example.invalid'>").encode()
        body = publish.make_body(raw, "123")
        self.assertIn(chr(96)*4 + "text", body)
        self.assertIn("actions/runs/123", body)
        with self.assertRaises(ValueError):
            publish.make_body(b"x"*32001, "123")

    def test_publisher_has_only_three_fixed_endpoint_shapes(self):
        with self.assertRaises(ValueError):
            publish.api("POST", "/issues/1/labels", "FIXTURE")
        with self.assertRaises(ValueError):
            publish.api("DELETE", "/issues/comments/1", "FIXTURE")

    def test_external_fork_event_stops_without_api(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "test-temp") as folder:
            event = Path(folder)/"event.json"
            event.write_text(json.dumps({"repository":{"full_name":publish.REPO},
                              "pull_request":{"head":{"repo":{"full_name":"other/repo"}}}}))
            with mock.patch.dict(os.environ, {"GITHUB_EVENT_PATH":str(event),
                                              "GITHUB_EVENT_NAME":"pull_request"}, clear=True):
                with mock.patch.object(publish, "api") as api:
                    with self.assertRaises(ValueError):
                        publish.main()
                    api.assert_not_called()

if __name__ == "__main__":
    unittest.main()
