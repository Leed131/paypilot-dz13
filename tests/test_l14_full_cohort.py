"""Synthetic offline Git fixtures; no real cohort data or provider calls."""
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lab_fixture_helpers", Path(__file__).with_name("test_l14_integration.py"))
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
guard, compute, scorer, git = lab.guard, lab.compute, lab.scorer, lab.git


class FullCohortTests(unittest.TestCase):
    def setUp(self):
        self.lab = lab.Fixtures(methodName="runTest")
        self.lab.setUp()
        self.repo, self.rows = self.lab.repo, self.lab.rows
        self.lab_pin = self.lab.pin
        old = self.repo / "evals/healer/proposals/B1.md"
        old.parent.mkdir(parents=True)
        old.write_text("Synthetic old proposal, after its own label seal.")
        self.commit("Historical lab proposal")
        for i in range(7, 11):
            row = dict(self.rows[0], build_id="B" + str(i), case_id="T" + str(i),
                       report="evals/healer/red_builds/B" + str(i) + "/report.json", set_hash="fixture" + str(i))
            report = dict(json.loads((self.repo / self.rows[0]["report"]).read_text()), set_hash=row["set_hash"])
            report["cases"] = [{"id": row["case_id"], "passed": False}]
            p = self.repo / row["report"]
            p.parent.mkdir(parents=True)
            if i == 7:
                self.trace_rel = "evals/healer/red_builds/B7/trace.json"
                self.trace = self.repo / self.trace_rel
                self.trace.write_text(json.dumps({"tool_calls": [{"name": "fixture_original_tool"}]}))
                report["cases"][0]["trace_file"] = self.trace_rel
            p.write_text(json.dumps(report))
            self.rows.append(row)
        self.lab.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
        self.pin = self.commit("New human labels, before their proposals")
        self.spec = {"schema": "l14-full-cohort-v1", "measurement_id": "full10-fixture",
                     "labels_commit": self.pin, "lab_labels_commit": self.lab_pin,
                     "build_ids": [r["build_id"] for r in self.rows],
                     "output_namespace": "evals/healer/measurements/full10-fixture",
                     "origin_labels_commits": {r["build_id"]: self.lab_pin if i < 6 else self.pin
                                                for i, r in enumerate(self.rows)}}
        self.spec_rel = "ci/full-cohort.fixture.json"
        self.write_spec()
        self.bundle = self.lab.base / "full-bundle"

    def tearDown(self):
        self.lab.tearDown()

    def commit(self, message):
        git(self.repo, "add", ".")
        git(self.repo, "commit", "--allow-empty", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def write_spec(self):
        p = self.repo / self.spec_rel
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(self.spec))
        self.commit("Trusted full-cohort specification")

    def prepare(self):
        return guard.prepare(self.repo, ROOT / "evals/agent/triage.py", self.bundle, self.pin, self.spec_rel)

    def reseal(self):
        self.lab.labels.write_text("".join(json.dumps(r) + "\n" for r in self.rows))
        self.pin = self.commit("Another label seal in fixture")
        self.spec["labels_commit"] = self.pin
        self.write_spec()

    def test_incremental_history_keeps_old_proposals_and_strips_labels(self):
        receipt = self.prepare()
        self.assertEqual(receipt["planned_logical_calls"], 20)
        raw = (self.bundle / "builds.unlabeled.jsonl").read_text()
        self.assertNotIn("SENTINEL", raw)
        self.assertEqual([json.loads(r)["build_id"] for r in raw.splitlines()], self.spec["build_ids"])
        self.assertFalse((self.bundle / "evals/healer/red_builds.jsonl").exists())
        self.assertEqual(receipt["traces"][self.trace_rel], guard.digest(self.trace.read_bytes()))
        self.assertEqual((self.bundle / self.trace_rel).read_bytes(), self.trace.read_bytes())
        again = self.lab.base / "second-bundle"
        guard.prepare(self.repo, ROOT / "evals/agent/triage.py", again, self.pin, self.spec_rel)
        self.assertEqual((again / "builds.unlabeled.jsonl").read_bytes(), raw.encode())

    def test_old_human_row_cannot_be_revised_during_expansion(self):
        self.rows[0]["human_reason"] = "Changed old human decision"
        self.reseal()
        with self.assertRaisesRegex(ValueError, "human row changed"):
            self.prepare()
        self.assertFalse(self.bundle.exists())

    def test_trace_changed_after_label_seal_stops_before_bundle(self):
        self.trace.write_text('{"tool_calls":[{"name":"changed_after_seal"}]}')
        with self.assertRaisesRegex(ValueError, "Trace bytes differ"):
            self.prepare()
        self.assertFalse(self.bundle.exists())

    def test_resealing_cannot_hide_a_trace_changed_after_its_original_seal(self):
        self.trace.write_text('{"tool_calls":[{"name":"changed_before_full_reseal"}]}')
        self.reseal()
        with self.assertRaisesRegex(ValueError, "Trace bytes differ"):
            self.prepare()

    def test_prepared_trace_tamper_stops_before_agent_import_or_provider(self):
        self.prepare()
        (self.bundle / self.trace_rel).write_text('{"tool_calls":[{"name":"bundle_tamper"}]}')
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "OFFLINE_FIXTURE"}, clear=True):
            with mock.patch.object(compute.importlib.util, "spec_from_file_location") as importer:
                with self.assertRaisesRegex(ValueError, "Trace bytes changed"):
                    compute.load_agent(self.bundle, self.lab.base / "attempt")
                importer.assert_not_called()
        self.assertFalse((self.lab.base / "attempt").exists())

    def test_prepared_trace_symlink_is_rejected_even_with_matching_bytes(self):
        self.prepare()
        outside = self.lab.base / "outside-trace.json"
        outside.write_bytes(self.trace.read_bytes())
        target = self.bundle / self.trace_rel
        target.unlink()
        target.symlink_to(outside)
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "OFFLINE_FIXTURE"}, clear=True):
            with self.assertRaisesRegex(ValueError, "regular internal file"):
                compute.load_agent(self.bundle, self.lab.base / "attempt")
        self.assertFalse((self.lab.base / "attempt").exists())

    def test_same_hash_agent_symlink_cannot_change_its_context_root(self):
        self.prepare()
        source = self.bundle / "evals/agent/triage.py"
        source.unlink()
        source.symlink_to(ROOT / "evals/agent/triage.py")
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "OFFLINE_FIXTURE"}, clear=True):
            with self.assertRaisesRegex(ValueError, "regular internal file"):
                compute.load_agent(self.bundle, self.lab.base / "attempt")
        self.assertFalse((self.lab.base / "attempt").exists())

    def test_deleted_proposal_cannot_hide_exposure_before_new_label_seal(self):
        saved = {str(p.relative_to(self.repo)): p.read_bytes() for p in self.repo.rglob("*")
                 if p.is_file() and ".git" not in p.parts}
        git(self.repo, "reset", "--hard", self.lab_pin)
        p = self.repo / "evals/healer/proposals/B7.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("Prior synthetic exposure")
        self.commit("Bad early proposal")
        p.unlink()
        self.commit("Deleting evidence cannot repair chronology")
        for rel, raw in saved.items():
            p = self.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)
        self.pin = self.commit("New labels after the bad proposal")
        self.spec["labels_commit"] = self.pin
        for bid in self.spec["build_ids"][6:]:
            self.spec["origin_labels_commits"][bid] = self.pin
        self.write_spec()
        with self.assertRaisesRegex(ValueError, "proposal precedes"):
            self.prepare()

    def test_deleted_full_measurement_output_before_seal_is_rejected(self):
        p = self.repo / self.spec["output_namespace"] / "proposals/B1.md"
        p.parent.mkdir(parents=True)
        p.write_text("Bad early full-cohort result")
        self.commit("Output before full labels")
        p.unlink()
        self.commit("Delete early output")
        self.reseal()
        with self.assertRaisesRegex(ValueError, "output before"):
            self.prepare()

    def test_uncommitted_spec_or_fewer_than_ten_stops_before_bundle(self):
        path = self.repo / self.spec_rel
        path.write_text("{}")
        with self.assertRaisesRegex(ValueError, "not committed"):
            self.prepare()
        self.spec["build_ids"].pop()
        self.write_spec()
        with self.assertRaisesRegex(ValueError, "ten unique"):
            self.prepare()

    def test_full_bundle_loads_without_provider_call(self):
        self.prepare()
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "OFFLINE_FIXTURE"}, clear=True):
            _, observer, rows, _ = compute.load_agent(self.bundle, self.lab.base / "attempt")
        self.assertEqual(len(rows), 10)
        self.assertEqual(observer.events, [])

    def test_calibration_coordinates_twenty_fake_calls_and_rejects_lab_six(self):
        calls = []
        agent = mock.Mock()
        agent.triage_one.side_effect = lambda b: (calls.append(b["build_id"] + ".triage") or
            ({"hypothesis": "environment", "action": "rerun"}, "offline-fixture"))
        agent.heal_one.side_effect = lambda b, h: (calls.append(b["build_id"] + ".heal") or
            ({"needs_human": True}, "offline-fixture"))
        out = self.lab.base / "fake-result"
        out.mkdir()
        compute.calibrate(agent, mock.Mock(), self.rows, out)
        self.assertEqual(len(calls), 20)
        self.assertEqual(json.loads((out / "measurement-review-required.json").read_text())["logical_calls_planned"], 20)
        with self.assertRaisesRegex(ValueError, "ten sealed"):
            compute.calibrate(agent, mock.Mock(), self.rows[:6], out)
        self.assertEqual(len(calls), 20)

    def test_ten_row_join_keeps_zero_autonomy_unobserved(self):
        out = self.lab.base / "score"
        out.mkdir()
        tri = [{"build_id": r["build_id"], "agent_hypothesis": "environment", "agent_action": "rerun"} for r in self.rows]
        heal = [{"build_id": r["build_id"], "proposal": {"needs_human": True,
            "blocked_by_boundary": False, "touches_surface": "system"}} for r in self.rows]
        (out / "triage.unlabeled.json").write_text(json.dumps(tri))
        (out / "heal.unlabeled.json").write_text(json.dumps(heal))
        value = scorer.score(self.repo, out, self.pin, ROOT / "scripts/heal_report.py", self.spec_rel)
        self.assertEqual(value["cases"], 10)
        self.assertIsNone(value["false_heal_rate_auto"]["pct"])
        self.assertIsNone(value["false_heal_rate_auto"]["ci"])

    def test_ci_review_rejects_wrong_repository_before_agent(self):
        with mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "Leed131/paypilot-dz13"}, clear=True):
            with self.assertRaisesRegex(ValueError, "different repository"):
                compute.review(mock.Mock(), mock.Mock(), Path("unused"), Path("unused"),
                    "https://github.com/Leed131/paypilot-dz12/actions/runs/123", "123")


if __name__ == "__main__":
    unittest.main()
