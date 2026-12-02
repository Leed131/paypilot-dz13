"""Trusted post-generation join; labels are never part of a model request."""
import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

def require(ok, message):
    if not ok:
        raise ValueError(message)

def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def score(root, out, labels_commit, official_scorer, cohort_spec=None):
    spec = importlib.util.spec_from_file_location("l14_guard", Path(__file__).with_name("l14_guard.py"))
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    labels, _ = guard.validate(root, labels_commit, cohort_spec)
    by_id = {r["build_id"]: r for r in labels}
    triage = json.loads((out / "triage.unlabeled.json").read_text())
    heal = json.loads((out / "heal.unlabeled.json").read_text())
    require(len(triage) == len(heal) == len(labels)
            and {r["build_id"] for r in triage} == set(by_id)
            and {r["build_id"] for r in heal} == set(by_id), "Incomplete calibration outputs.")
    for row in triage:
        truth = by_id[row["build_id"]]
        row.update(label=truth["label"], correct_action=truth["correct_action"],
                   agrees=row["agent_hypothesis"] == truth["label"],
                   action_agrees=row["agent_action"] == truth["correct_action"])
    for row in heal:
        truth = by_id[row["build_id"]]
        prop = row["proposal"]
        require(type(prop.get("needs_human")) is bool and type(prop.get("blocked_by_boundary")) is bool,
                "Malformed proposal flags require review, not a fabricated score.")
        row.update(label=truth["label"], correct_action=truth["correct_action"])
    write(out / "triage_result.json", triage)
    write(out / "heal_result.json", heal)
    require(guard.digest(official_scorer.read_bytes()) ==
            "2852f2d234da96665b91ecdd3c7f4e99bac14fb6df81d530cf1bbf0d4dc6b9c5",
            "Official score implementation changed.")
    run = subprocess.run([sys.executable, str(official_scorer), "--healer-dir", str(out)],
                         check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    (out / "score.kit-output.txt").write_text(run.stdout, encoding="utf-8")
    kit_score = json.loads((out / "score.json").read_text())
    write(out / "score.kit-raw.json", kit_score)
    if kit_score["false_heal_rate_auto"]["total"] == 0:
        kit_score["false_heal_rate_auto"].update(pct=None, ci=None, available=False,
                                                reason="No autonomous proposals; rate is not observed.")
    kit_score["requires_manual_diff_surface_review"] = True
    kit_score["classification_source"] = "Unmodified kit substring classifier; not final audited diff classification."
    write(out / "score.json", kit_score)
    return kit_score

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels-commit", required=True)
    parser.add_argument("--official-scorer", type=Path, required=True)
    parser.add_argument("--cohort-spec")
    args = parser.parse_args()
    score(args.root, args.out, args.labels_commit, args.official_scorer, args.cohort_spec)

if __name__ == "__main__":
    main()
