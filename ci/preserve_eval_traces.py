"""Preserve complete evaluator traces only after a bounded, fail-closed scan."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

MAX_FILE_BYTES = 2_000_000
MAX_TOTAL_BYTES = 25_000_000
MAX_FILES = 1000
PREFIXES = (b"sk-or-v1-", b"sk-ant-", b"sk-proj-")


def files_below(directory, root):
    for ancestor in (directory, *directory.parents):
        if ancestor == root:
            break
        if ancestor.is_symlink():
            raise ValueError("Symlink artifact input.")
    if not directory.exists():
        return []
    if not directory.is_dir():
        raise ValueError("Artifact input is not a directory.")
    found = []
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or root not in path.resolve().parents:
            raise ValueError("Escaping or symlink artifact input.")
        if path.is_dir():
            continue
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError("Non-regular artifact input.")
        found.append(path)
        if len(found) > MAX_FILES:
            raise ValueError("Too many artifact inputs.")
    return found


def preserve(root):
    root = Path(root).resolve()
    source, artifact = root / "reports/traces", root / "reports/ci"
    destination, manifest_path = artifact / "traces", artifact / "trace-manifest.json"
    if destination.exists() or manifest_path.exists():
        raise ValueError("Existing trace evidence is never overwritten.")
    secrets = tuple(value.encode() for name in (
        "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"
    ) if (value := os.environ.get(name, "")))
    trace_paths = [p for p in files_below(source, root) if p.suffix == ".json"]
    inputs = files_below(artifact, root) + trace_paths
    if len(inputs) > MAX_FILES:
        raise ValueError("Too many artifact inputs.")
    total, traces = 0, []
    for path in inputs:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Oversized artifact input.")
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_BYTES + 1)
        total += len(raw)
        if len(raw) > MAX_FILE_BYTES or total > MAX_TOTAL_BYTES:
            raise ValueError("Artifact byte budget exceeded.")
        name = str(path.relative_to(root)).encode()
        if len(name) > 500 or any(x in raw or x in name for x in secrets + PREFIXES):
            raise ValueError("Credential-like artifact data; upload must be blocked.")
        if path in trace_paths:
            json.loads(raw)
            traces.append((path.relative_to(source), raw))
    manifest = {"schema": "eval-trace-artifact-v1", "source_present": source.is_dir(),
                "file_count": len(traces), "files": [
                    {"path": str(p), "bytes": len(raw),
                     "sha256": hashlib.sha256(raw).hexdigest()} for p, raw in traces]}
    artifact.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".trace-stage-", dir=str(artifact)) as name:
        stage = Path(name)
        (stage / "traces").mkdir()
        for relative, raw in traces:
            target = stage / "traces" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (stage / "traces").replace(destination)
        (stage / "manifest.json").replace(manifest_path)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        result = preserve(args.root)
    except Exception:
        print("Trace artifact validation failed; upload must be blocked.", file=sys.stderr)
        raise SystemExit(1) from None
    print("Preserved %d complete trace files." % result["file_count"])
