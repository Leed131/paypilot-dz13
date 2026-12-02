"""Offline label-free bundle guard; lab-six or explicitly sealed full cohort."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess
from types import SimpleNamespace

BASELINE_AGENT_SHA = "88bebf0c92389d42dd564a9285964daf367895d8c2f94460375afbc1ad5c8fa3"
BUILD_IDS = {"B1", "B2", "B3", "B4", "B5", "B6"}
LABELS = {"real_defect", "stale_case", "flaky", "environment"}
ACTIONS = {"fix_system", "fix_case", "move_layer", "rerun"}
BANNED_KEYS = {"label", "correct_action", "human_reason", "labeled_on", "label_source"}
FACT_FIELDS = ("build_id", "case_id", "report", "failure_detail", "evidence", "pr_context")
VERSION_FIELDS = {"prompt_version", "set_hash", "profile", "judge_model", "rubric_version", "elapsed"}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL)

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

def scrub(value):
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items() if key not in BANNED_KEYS}
    if isinstance(value, list):
        return [scrub(item) for item in value]
    return value

def factual_row(row):
    return scrub({key: row[key] for key in FACT_FIELDS if key in row})

def within(root, relative):
    require(isinstance(relative, str), "Expected a relative evidence path.")
    path = Path(relative)
    require(not path.is_absolute() and ".." not in path.parts, "Evidence path escapes its bundle.")
    resolved = (root / path).resolve()
    require(root.resolve() in resolved.parents, "Evidence path escapes its bundle.")
    require(resolved.is_file() and not (root / path).is_symlink(), "Evidence must be a regular file.")
    return resolved

def sealed_trace(root, relative, seals):
    raw = within(root, relative).read_bytes()
    for pin in set(seals):
        require(git(root, "show", pin + ":" + relative) == raw,
                "Trace bytes differ from an original/full label seal.")
    return digest(raw)

def validate(root, expected_labels_commit, cohort_spec=None):
    root = root.resolve()
    if cohort_spec is not None:
        spec = importlib.util.spec_from_file_location("l14_full_cohort", Path(__file__).with_name("l14_full_cohort.py"))
        full = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(full)
        # A separate full-cohort path preserves the original six-build review contract.
        current = SimpleNamespace(**{name: globals()[name]
            for name in ("require", "within", "sealed_trace", "git", "digest", "LABELS", "ACTIONS", "VERSION_FIELDS")})
        return full.validate(root, expected_labels_commit, cohort_spec, current)
    require(re.fullmatch(r"[a-f0-9]{40}", expected_labels_commit or ""), "Set the reviewed six-label commit pin first.")
    labels_rel = "evals/healer/red_builds.jsonl"
    labels_raw = within(root, labels_rel).read_bytes()
    require(git(root, "show", expected_labels_commit + ":" + labels_rel) == labels_raw,
            "Working labels differ from the pinned six-label commit.")
    git(root, "merge-base", "--is-ancestor", expected_labels_commit, "HEAD")
    require(not git(root, "ls-tree", "-r", "--name-only", expected_labels_commit,
                    "--", "evals/healer/proposals/").strip(),
            "Labels must be committed before any proposal file.")
    rows = [json.loads(line) for line in labels_raw.decode().splitlines() if line.strip()]
    require(len(rows) == 6 and {r.get("build_id") for r in rows} == BUILD_IDS, "Exactly B1 through B6 are required.")
    hashes, traces = {}, {}
    for row in rows:
        require(row.get("label") in LABELS and row.get("correct_action") in ACTIONS, "Incomplete human label/action.")
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}", row.get("labeled_on", "")), "Missing human label date.")
        require(isinstance(row.get("evidence"), dict) and row["evidence"], "Missing factual evidence.")
        bid = row["build_id"]
        relative = row.get("report", "")
        require(relative.startswith("evals/healer/red_builds/" + bid + "/"), "Wrong build report path.")
        raw = within(root, relative).read_bytes()
        require(git(root, "show", expected_labels_commit + ":" + relative) == raw,
                "Report bytes differ from the pinned label commit.")
        report = json.loads(raw)
        require(VERSION_FIELDS.issubset(report), "A report is missing version fields.")
        require(report.get("exit_code") == 1 and report.get("failed", 0) > 0, "A cohort report is not red.")
        require(row.get("set_hash") == report["set_hash"] and row.get("prompt_version") == report["prompt_version"],
                "Label metadata disagrees with the immutable report.")
        for case in report.get("cases", []):
            if case.get("trace_file"):
                trace = case["trace_file"]
                traces[trace] = sealed_trace(root, trace, [expected_labels_commit])
        hashes[relative] = digest(raw)
    require(len(set(hashes.values())) == 6, "Duplicate raw report samples are not independent builds.")
    return rows, {"labels_commit": expected_labels_commit, "labels_sha256": digest(labels_raw),
                  "reports": hashes, "traces": traces}

def prepare(root, trusted_agent, out, labels_commit, cohort_spec=None):
    rows, receipt = validate(root, labels_commit, cohort_spec)
    require(digest(trusted_agent.read_bytes()) == BASELINE_AGENT_SHA, "Baseline agent source changed before measurement.")
    require(not out.exists(), "Use a fresh output directory; existing evidence is never overwritten.")
    out.mkdir(parents=True)
    agent_dest = out / "evals/agent/triage.py"
    agent_dest.parent.mkdir(parents=True)
    shutil.copyfile(trusted_agent, agent_dest)
    sanitized = []
    for row in sorted(rows, key=lambda r: int(r["build_id"][1:])):
        item = factual_row(row)
        relative = item["report"]
        dest = out / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(within(root, relative), dest)
        report = read_json(dest)
        for case in report.get("cases", []):
            if case.get("trace_file"):
                trace_rel = case["trace_file"]
                target = out / trace_rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(within(root, trace_rel), target)
                require(digest(target.read_bytes()) == receipt["traces"][trace_rel],
                        "Trace bytes changed during bundle preparation.")
        sanitized.append(item)
    payload = out / "builds.unlabeled.jsonl"
    payload.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in sanitized), encoding="utf-8")
    receipt.update(schema="l14-model-input-bundle-v1", model_calls=0,
                   agent_sha256=BASELINE_AGENT_SHA, build_ids=[r["build_id"] for r in sanitized],
                   unlabeled_sha256=digest(payload.read_bytes()),
                   excluded_groundtruth_fields=sorted(BANNED_KEYS))
    (out / "input-manifest.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels-commit", required=True)
    parser.add_argument("--cohort-spec", help="Committed full-cohort specification; absent keeps the lab-six contract.")
    args = parser.parse_args()
    receipt = prepare(args.root, args.agent, args.out, args.labels_commit, args.cohort_spec)
    print(json.dumps({"guard": "passed_without_model_calls", "labels_commit": receipt["labels_commit"],
                      "builds": len(receipt["build_ids"])}))

if __name__ == "__main__":
    main()
