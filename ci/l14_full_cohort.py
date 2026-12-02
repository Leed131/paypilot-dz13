"""Validate an incremental full cohort without relabeling the sealed lab six."""
import json
import re
from datetime import date


def index(raw, require):
    rows = {}
    for line in raw.splitlines(keepends=True):
        if not line.strip():
            continue
        row = json.loads(line)
        bid = row.get("build_id")
        require(isinstance(bid, str) and re.fullmatch(r"B[1-9][0-9]*", bid), "Invalid build id.")
        require(bid not in rows, "Duplicate build id.")
        rows[bid] = (row, line)
    return rows


def validate(root, labels_commit, spec_path, g):
    require = g.require
    spec_path = g.within(root, str(spec_path))
    spec_rel = str(spec_path.relative_to(root))
    spec_raw = spec_path.read_bytes()
    require(g.git(root, "show", "HEAD:" + spec_rel) == spec_raw, "Cohort specification is not committed.")
    spec = json.loads(spec_raw)
    require(spec.get("schema") == "l14-full-cohort-v1", "Unknown full-cohort schema.")
    require(spec.get("labels_commit") == labels_commit, "Cohort label pin mismatch.")
    require(re.fullmatch(r"[a-f0-9]{40}", labels_commit or ""), "Set the actual full label commit first.")
    ids = spec.get("build_ids")
    require(isinstance(ids, list) and len(ids) >= 10, "At least ten unique builds required.")
    require(all(isinstance(b, str) and re.fullmatch(r"B[1-9][0-9]*", b) for b in ids), "Invalid cohort build id.")
    require(len(set(ids)) == len(ids), "Duplicate cohort build id.")
    require(ids == sorted(ids, key=lambda b: int(b[1:])), "Use stable numeric build order.")
    name = spec.get("measurement_id", "")
    require(re.fullmatch(r"full[0-9]+-[a-z0-9-]+", name), "Invalid measurement id.")
    namespace = "evals/healer/measurements/" + name
    require(spec.get("output_namespace") == namespace, "Unexpected measurement output namespace.")
    # Even deleted files count: a later deletion must not conceal prior proposals.
    require(not g.git(root, "log", "--format=%H", labels_commit, "--", namespace).strip(),
            "This measurement had output before its full label seal.")
    g.git(root, "merge-base", "--is-ancestor", labels_commit, "HEAD")
    labels_rel = "evals/healer/red_builds.jsonl"
    raw = g.within(root, labels_rel).read_bytes()
    require(g.git(root, "show", labels_commit + ":" + labels_rel) == raw, "Working full labels differ from their seal.")
    current = index(raw, require)
    require(set(current) == set(ids), "Cohort ids do not match the full labels.")
    origins = spec.get("origin_labels_commits", {})
    require(isinstance(origins, dict) and set(origins) == set(ids), "Every build needs its original label seal.")
    lab_pin = spec.get("lab_labels_commit", "")
    require(re.fullmatch(r"[a-f0-9]{40}", lab_pin), "Set the original lab label seal.")
    require(all(b in origins and origins[b] == lab_pin for b in ("B1", "B2", "B3", "B4", "B5", "B6")),
            "The sealed original six must remain in the full cohort.")
    origin_rows = {}
    hashes, traces = {}, {}
    for bid in ids:
        row, line = current[bid]
        pin = origins[bid]
        require(isinstance(pin, str) and re.fullmatch(r"[a-f0-9]{40}", pin), "Unset original label seal.")
        g.git(root, "merge-base", "--is-ancestor", pin, labels_commit)
        if pin not in origin_rows:
            origin_rows[pin] = index(g.git(root, "show", pin + ":" + labels_rel), require)
        require(bid in origin_rows[pin] and origin_rows[pin][bid][1] == line,
                "A human row changed after its original seal.")
        paths = ["evals/healer/proposals/" + bid + suffix for suffix in (".md", ".json")]
        paths += [namespace + "/proposals/" + bid + suffix for suffix in (".md", ".json")]
        require(not g.git(root, "log", "--format=%H", pin, "--", *paths).strip(),
                "A build proposal precedes its original label seal.")
        require(row.get("label") in g.LABELS and row.get("correct_action") in g.ACTIONS,
                "Incomplete human label/action.")
        require(isinstance(row.get("labeled_on"), str)
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["labeled_on"]), "Missing human label date.")
        date.fromisoformat(row["labeled_on"])
        require(isinstance(row.get("evidence"), dict) and row["evidence"], "Missing factual evidence.")
        rel = row.get("report", "")
        require(isinstance(rel, str) and rel.startswith("evals/healer/red_builds/" + bid + "/"), "Wrong report path.")
        report_raw = g.within(root, rel).read_bytes()
        require(g.git(root, "show", labels_commit + ":" + rel) == report_raw
                and g.git(root, "show", pin + ":" + rel) == report_raw, "An immutable report changed.")
        report = json.loads(report_raw)
        require(g.VERSION_FIELDS.issubset(report), "Report lacks version fields.")
        require(report.get("exit_code") == 1 and report.get("failed", 0) > 0, "Cohort report is not red.")
        require(row.get("set_hash") == report["set_hash"] and row.get("prompt_version") == report["prompt_version"],
                "Label metadata disagrees with report.")
        for case in report.get("cases", []):
            if case.get("trace_file"):
                trace = case["trace_file"]
                traces[trace] = g.sealed_trace(root, trace, [pin, labels_commit])
        hashes[rel] = g.digest(report_raw)
    require(len(set(hashes.values())) == len(ids), "Duplicate report samples.")
    return [current[bid][0] for bid in ids], {
        "labels_commit": labels_commit, "labels_sha256": g.digest(raw), "reports": hashes, "traces": traces,
        "measurement_id": name, "output_namespace": namespace,
        "cohort_spec": spec_rel, "cohort_spec_sha256": g.digest(spec_raw),
        "origin_labels_commits": origins, "planned_logical_calls": 2 * len(ids),
    }
