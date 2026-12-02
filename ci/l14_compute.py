"""Explicit baseline review/cohort invocation; output artifacts only, never applies a diff."""
import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import time
import urllib.error

AGENT_SHA = "88bebf0c92389d42dd564a9285964daf367895d8c2f94460375afbc1ad5c8fa3"
BANNED = {"label", "correct_action", "human_reason", "labeled_on", "label_source"}
MODEL = "anthropic/claude-haiku-5.5"
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def no_labels(value):
    if isinstance(value, dict):
        return not (set(value) & BANNED) and all(no_labels(v) for v in value.values())
    if isinstance(value, list):
        return all(no_labels(v) for v in value)
    return True

def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def bundled_file(bundle, relative):
    require(isinstance(relative, str), "Expected a relative bundle path.")
    rel = Path(relative)
    require(not rel.is_absolute() and ".." not in rel.parts, "Path escapes the prepared bundle.")
    path = bundle / rel
    require(path.is_file() and not path.is_symlink()
            and path.resolve() == bundle.resolve() / rel,
            "Bundle evidence must be a regular internal file.")
    return path.resolve()

class ObservedResponse:
    def __init__(self, response, event, finish):
        self.response, self.event, self.finish = response, event, finish
    def __enter__(self):
        self.response.__enter__()
        return self
    def read(self, *args):
        raw = self.response.read(*args)
        key = os.environ.get("OPENROUTER_API_KEY", "")
        require(not key or key.encode() not in raw, "Provider returned a credential; discard the private response.")
        try:
            body = json.loads(raw)
            usage = body.get("usage", {})
            self.event["usage"] = {k: v for k, v in usage.items()
                                   if k in {"prompt_tokens", "completion_tokens", "total_tokens", "cost"}
                                   and type(v) in (int, float) and math.isfinite(v) and v >= 0}
            model = body.get("model", "")
            if re.fullmatch(r"[A-Za-z0-9._:/-]{1,160}", model):
                self.event["response_model"] = model
        except (ValueError, TypeError, AttributeError):
            pass
        self.event["status"] = "response_read"
        return raw
    def __exit__(self, kind, value, traceback):
        try:
            return self.response.__exit__(kind, value, traceback)
        finally:
            self.finish(self.event)

class Observer:
    def __init__(self, opener, output):
        self.opener, self.output, self.events = opener, output, []
        self.logical_call = "unset"
    def save(self):
        write(self.output / "provider-attempts.json",
              [{k: v for k, v in e.items() if k != "_start"} for e in self.events])
    def finish(self, event):
        event["elapsed_ms"] = round((time.monotonic() - event.pop("_start")) * 1000)
        self.save()
    def open(self, request, timeout=60):
        require(request.full_url == ENDPOINT and request.get_method() == "POST", "Unapproved model endpoint.")
        body = json.loads(request.data)
        require(body.get("model") == MODEL, "Unexpected model tag.")
        user = body["messages"][-1]["content"]
        key = os.environ.get("OPENROUTER_API_KEY", "")
        require(not key or key not in request.data.decode(), "A credential entered the model payload.")
        start = user.find("{")
        require(start >= 0 and no_labels(json.loads(user[start:])), "Ground truth leaked into model input.")
        event = {"number": len(self.events) + 1, "logical_call": self.logical_call,
                 "status": "intent", "request_model": MODEL, "_start": time.monotonic()}
        self.events.append(event)
        self.save()
        try:
            response = self.opener.open(request, timeout=timeout)
            event["http_status"] = response.status
            return ObservedResponse(response, event, self.finish)
        except BaseException as error:
            event["status"] = "failed"
            if isinstance(error, urllib.error.HTTPError):
                event["http_status"] = error.code
            self.finish(event)
            raise

def load_agent(bundle, out):
    manifest = json.loads(bundled_file(bundle, "input-manifest.json").read_text())
    source = bundled_file(bundle, "evals/agent/triage.py")
    require(digest(source.read_bytes()) == AGENT_SHA == manifest["agent_sha256"], "Baseline source identity mismatch.")
    raw = bundled_file(bundle, "builds.unlabeled.jsonl").read_bytes()
    require(digest(raw) == manifest["unlabeled_sha256"], "Input bundle changed.")
    rows = [json.loads(line) for line in raw.decode().splitlines() if line.strip()]
    require(len(rows) >= 6 and len(rows) == len(manifest["build_ids"])
            and [r.get("build_id") for r in rows] == manifest["build_ids"]
            and no_labels(rows), "Expected the exact sealed label-free cohort.")
    trace_refs = set()
    for path, expected in manifest["reports"].items():
        report_raw = bundled_file(bundle, path).read_bytes()
        require(digest(report_raw) == expected, "Raw report changed after guard.")
        trace_refs.update(c["trace_file"] for c in json.loads(report_raw).get("cases", []) if c.get("trace_file"))
    trace_hashes = manifest.get("traces", {})
    require(isinstance(trace_hashes, dict) and set(trace_hashes) == trace_refs,
            "Every referenced trace needs a sealed manifest digest.")
    for path, expected in trace_hashes.items():
        require(digest(bundled_file(bundle, path).read_bytes()) == expected, "Trace bytes changed after guard.")
    require(os.environ.get("OPENROUTER_API_KEY", "").strip(), "Missing approved provider key.")
    require(not out.exists(), "Existing attempt is export-only; do not silently repeat paid calls.")
    out.mkdir(parents=True)
    write(out / "attempt.json", {"status": "intent", "mode": "not_yet_started",
                                "labels_commit": manifest["labels_commit"], "agent_sha256": AGENT_SHA})
    spec = importlib.util.spec_from_file_location("l14_baseline_agent", source)
    agent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent)
    observer = Observer(agent._opener, out)
    agent._opener = observer
    return agent, observer, rows, manifest

def review(agent, observer, report, out, run_url, run_id):
    require(re.fullmatch(r"https://github.com/Leed131/paypilot-dz1[23]/actions/runs/\d+", run_url),
            "Use the current GitHub run URL.")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if repository:
        require(repository in {"Leed131/paypilot-dz12", "Leed131/paypilot-dz13"}
                and run_url.startswith("https://github.com/" + repository + "/actions/runs/"),
                "Run evidence belongs to a different repository.")
    require(report.is_file() and not report.is_symlink(), "Current-run report must be a regular file.")
    raw = json.loads(report.read_text())
    require(not any(c.get("trace_file") for c in raw.get("cases", [])),
            "Unexpected trace pointers in this report-only CI artifact; do not read external files.")
    require(all(k in raw for k in ("prompt_version", "set_hash", "profile", "judge_model", "rubric_version", "elapsed")),
            "Missing report metadata.")
    original_ask = agent._ask
    def ask(system, prompt):
        observer.logical_call = "review.triage" if system == agent.SYSTEM_TRIAGE else "review.heal"
        return original_ask(system, prompt)
    agent._ask = ask
    args = argparse.Namespace(report=str(report.resolve()), run_id=run_id,
                              artifact_url=run_url, pr_context=os.environ.get("PR_BODY", ""),
                              out=str(out / "review.raw.md"))
    agent.cmd_review(args)
    agent._ask = original_ask
    text = (out / "review.raw.md").read_text()
    lines = [line for line in text.splitlines() if "Agent permissions:" not in line]
    failing = [c["id"] for c in raw.get("cases", []) if not c.get("passed")]
    lines += ["", "Integration facts: compute token has contents: read and no PR-write.",
              "A separate fixed publisher uses a PR-write token to post only this comment.",
              "Configured model tag: " + MODEL + ".",
              "Baseline review selected the first failed case: " + (failing[0] if failing else "unit_tests") + ".",
              "This mixed-failure CI comment is separate from the six-build calibration.",
              "No proposal was applied; no source file was pushed or merged."]
    (out / "comment.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write(out / "review-input.json", {"report_sha256": digest(report.read_bytes()),
                                     "first_failed_case": failing[0] if failing else "unit_tests",
                                     "failed_case_ids": failing, "raw_starter_comment_preserved": True})

def calibrate(agent, observer, rows, out):
    require(len(rows) >= 10, "Full homework calibration needs at least ten sealed builds.")
    triage, heal = [], []
    for build in rows:
        bid = build["build_id"]
        observer.logical_call = bid + ".triage"
        tri, model = agent.triage_one(build)
        triage.append({"build_id": bid, "case_id": build.get("case_id"),
                       "agent_hypothesis": tri["hypothesis"], "agent_action": tri["action"],
                       "evidence": tri.get("evidence"), "confidence": tri.get("confidence"),
                       "model": model, "baseline_triage": tri})
        write(out / "triage.unlabeled.json", triage)
        observer.logical_call = bid + ".heal"
        proposal, model = agent.heal_one(build, tri["hypothesis"])
        item = {"build_id": bid, "case_id": build.get("case_id"), "hypothesis": tri["hypothesis"],
                "action": tri["action"], "proposal": proposal, "model": model}
        heal.append(item)
        agent._write_proposal_files(out / "proposals", bid, item)
        write(out / "heal.unlabeled.json", heal)
    write(out / "measurement-review-required.json", {
        "logical_calls_planned": 2 * len(rows),
        "provider_attempts_are_observed_separately": True,
        "manual_diff_surface_audit_required": True,
        "reason": "Starter substring classifier does not cover every workflow/gate/runs/tolerance change.",
        "zero_autonomous_denominator_must_be_NA_not_zero": True})

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["review", "calibrate"])
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--run-url")
    parser.add_argument("--run-id", default="")
    args = parser.parse_args()
    if args.mode == "calibrate":
        require(os.environ.get("L14_ALLOW_CALIBRATION") == "explicit-once", "Explicit cohort invocation required.")
    agent, observer, rows, manifest = load_agent(args.bundle.resolve(), args.out.resolve())
    try:
        if args.mode == "review":
            require(args.report is not None, "Current-run report is required.")
            review(agent, observer, args.report, args.out, args.run_url, args.run_id)
        else:
            calibrate(agent, observer, rows, args.out)
        write(args.out / "attempt.json", {"status": "complete", "mode": args.mode,
              "labels_commit": manifest["labels_commit"], "provider_attempts": len(observer.events)})
    except BaseException as error:
        write(args.out / "attempt.json", {"status": "stopped_do_not_retry_automatically",
              "mode": args.mode, "error_type": type(error).__name__,
              "labels_commit": manifest["labels_commit"], "provider_attempts": len(observer.events)})
        raise RuntimeError("Healer attempt stopped; preserve artifacts and review before any new paid invocation.") from None

if __name__ == "__main__":
    main()
