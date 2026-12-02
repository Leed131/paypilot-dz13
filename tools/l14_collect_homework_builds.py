#!/usr/bin/env python3
"""Collect fresh L14 homework B7--B10 on an isolated Mac stand; Python 3.9 stdlib only.

No healer, assigned labels, proposals, GitHub writes, installs or original-stand edits.
After any durable evaluator intent, a repeat invocation only exports existing evidence.
"""

import argparse
from datetime import datetime, timezone
import difflib
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
import zipfile

REPO = "Leed131/paypilot-dz12"
SOURCE_COMMIT = "afc37c5949324246354691571a767b318482d4d6"
STAND_REPO = "sergeytkachenko/paypilot-stand-shared"
STAND_COMMIT = "74f1995ca8e8e64e4526e374535c2c4e71a2bde1"
L11_REPO = "Leed131/paypilot-dz10"
L11_COMMIT = "f5ef08fa215d369603116328000729d10cebba82"
ORIGINAL = "l08-stand-stand-1"
MODEL = "anthropic/claude-haiku-5.5"
VERSION_FIELDS = ("prompt_version", "set_hash", "profile", "judge_model", "rubric_version", "elapsed")
CONTROL_REPEATS = 5
INVALID_MODEL = "l14-invalid-provider/l14-homework-model-does-not-exist"
FALLBACK = {"id": "B7-fallback", "sets": "l03", "cases": "DIS-007", "defects": "D26"}
SCENARIOS = (
    {"id": "B8", "sets": "l03", "cases": "DIS-006", "defects": "D19"},
    {"id": "B9", "sets": "l04", "cases": "RET-108", "defects": ""},
    {"id": "B10", "sets": "l03", "cases": "LIM-003", "defects": "", "environment_error": True},
)
SCHEMA = "l14-homework-red-build-collection-v1"
SECRETS = []


class SafeError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise SafeError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def redact(text):
    for value in SECRETS:
        if value:
            text = text.replace(value, "[REDACTED]")
    return text


def safe_bytes(data):
    require(not any(value.encode() in data for value in SECRETS if value),
            "Дані містять приватний ключ; їх не записано до доказів.")
    require(b"sk-or-v1-" not in data, "Неочікуваний credential-подібний рядок; експорт зупинено.")
    return data


def save(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = safe_bytes((json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode())
    temp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    fd = os.open(str(temp), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)
    fd = os.open(str(path.parent), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(path):
    require(path.is_file() and not path.is_symlink(), "Файл checkpoint відсутній або небезпечний; нових запусків немає.")
    try:
        out = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        raise SafeError("Checkpoint пошкоджений; повторний запуск evaluator заборонено.") from None
    require(isinstance(out, dict), "Неправильний checkpoint; нових запусків немає.")
    return out


def child_environment():
    allowed = {"HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR", "USER", "LOGNAME", "SHELL"}
    env = {k: v for k, v in os.environ.items() if k in allowed}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1")
    return env


def private(args, env, allowed=(0,), timeout=90):
    try:
        p = subprocess.run([str(x) for x in args], env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        raise SafeError("Службова команда не завершилась; приватний вивід не збережено.") from None
    require(p.returncode in allowed, "Службова команда не виконалась (exit %s); приватний вивід не збережено." % p.returncode)
    return p.stdout


def run(args, cwd, env, log, allowed=(0,), timeout=900):
    """Drain redacted output; terminate this invocation's process group on interruption."""
    p = subprocess.Popen([str(x) for x in args], cwd=str(cwd), env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
    errors = []
    def drain():
        try:
            with Path(log).open("w", encoding="utf-8") as handle:
                for line in iter(p.stdout.readline, b""):
                    handle.write(redact(line.decode("utf-8", errors="replace")))
                    handle.flush()
        except BaseException:
            errors.append("log_capture_failed")
    worker = threading.Thread(target=drain, daemon=True)
    worker.start()
    start = beat = time.monotonic()
    try:
        while p.poll() is None:
            time.sleep(0.25)
            require(time.monotonic() - start < timeout, "Команда перевищила час; повторних платних викликів немає.")
            if time.monotonic() - beat > 25:
                print("Виконується %s (%d с)…" % (Path(log).stem, time.monotonic() - start), flush=True)
                beat = time.monotonic()
    except BaseException:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(timeout=8)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
        raise
    finally:
        worker.join(timeout=10)
        p.stdout.close()
    require(not errors and not worker.is_alive(), "Не вдалося безпечно зберегти журнал; нових спроб немає.")
    require(p.returncode in allowed, "Команда %s завершилася exit %s; доказ збережено." % (Path(log).stem, p.returncode))
    return p.returncode


def inspect_container(name, env):
    try:
        rows = json.loads(private(["docker", "inspect", name], env))
        require(isinstance(rows, list) and len(rows) == 1, "Контейнер не визначено однозначно.")
        info = rows[0]
        require(info["State"]["Running"] is True, "Потрібен запущений контейнер стенду.")
        pairs = [row.split("=", 1) for row in info["Config"].get("Env", []) if "=" in row]
        return info, dict(pairs)
    except (ValueError, KeyError, TypeError):
        raise SafeError("Неочікуваний Docker inspect; його вміст не збережено.") from None


def tracked_hashes(root, env):
    names = private(["git", "-C", root, "ls-files", "-z"], env).decode().split("\0")
    hashes = {}
    for name in names:
        if not name or Path(name).name == ".env":
            continue
        path = root / name
        require(path.is_file() and not path.is_symlink(), "Відстежуваний файл джерел відсутній або є symlink.")
        hashes[name] = sha(path.read_bytes())
    return hashes


def original_snapshot(env):
    info, values = inspect_container(ORIGINAL, env)
    require(info.get("Name") == "/" + ORIGINAL, "Знайдено інший початковий контейнер.")
    require(values.get("LLM_PROVIDER") == "openrouter" and values.get("LLM_MODEL") == MODEL,
            "Провайдер або модель початкового стенду змінилися.")
    key = values.get("OPENROUTER_API_KEY", "")
    require(key.strip() and not any(c in key for c in "\r\n\0"), "Ключ у початковому стенді відсутній або має неправильний формат.")
    if key not in SECRETS:
        SECRETS.append(key)
    alignment = {k: values.get(k, "") for k in ("LLM_TEMPERATURE", "LLM_REASONING", "MAX_AGENT_STEPS", "SUMMARIZE_AFTER_STEPS", "CLOCK_OVERRIDE")}
    require(alignment == {"LLM_TEMPERATURE": "", "LLM_REASONING": "", "MAX_AGENT_STEPS": "12",
                          "SUMMARIZE_AFTER_STEPS": "8", "CLOCK_OVERRIDE": "2026-09-15T10:00:00Z"},
            "Початкові умови відрізняються від виміряних у L13; нічого не змінено.")
    source = Path(info["Config"].get("Labels", {}).get("com.docker.compose.project.working_dir", ""))
    require(source.is_absolute() and source.is_dir(), "Джерела початкового стенду не знайдено.")
    require(private(["git", "-C", source, "rev-parse", "HEAD"], env).decode().strip() == STAND_COMMIT,
            "Початковий stand checkout відрізняється; нічого не змінено.")
    dotenv = source / ".env"
    require(not dotenv.is_symlink(), "Початковий .env є symlink; нічого не змінено.")
    public_code = """import hashlib,json,urllib.request
g=lambda p:json.load(urllib.request.urlopen('http://127.0.0.1:8000'+p,timeout=10))
p=g('/api/_test/prompt');d=g('/api/_test/defects');c=g('/api/_test/clock')
print(json.dumps({'profile':d.get('profile'),'active':d.get('active'),'extra':d.get('extra_defects'),'clock':c,'prompt_sha256':hashlib.sha256(p.get('text','').encode()).hexdigest()}))
"""
    public = json.loads(private(["docker", "exec", ORIGINAL, "python", "-c", public_code], env))
    snapshot = {"container": ORIGINAL, "container_id": info["Id"], "source": str(source),
                "configuration_sha256": sha(json.dumps(info["Config"], sort_keys=True).encode()),
                "tracked_sources_sha256": sha(json.dumps(tracked_hashes(source, env), sort_keys=True).encode()),
                "dotenv_sha256": sha(dotenv.read_bytes()) if dotenv.is_file() else None,
                "public": public}
    return key, alignment, snapshot


def clone_pin(repo, commit, dest, env, log):
    require(not dest.exists(), "Окремий checkout уже існує; його збережено без змін.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["git", "-c", "credential.helper=", "clone", "--no-checkout", "https://github.com/" + repo + ".git", dest], dest.parent, env, log)
    private(["git", "-C", dest, "checkout", "--detach", commit], env)
    require(private(["git", "-C", dest, "rev-parse", "HEAD"], env).decode().strip() == commit, "Неправильний commit джерел.")


def inventory(root, traces=False):
    base = root / "reports"
    paths = (base / "traces").rglob("*.json") if traces else base.glob("run-*.json")
    return {str(p.relative_to(base)): sha(p.read_bytes()) for p in paths}


def capture_new(root, before, trace_before, dest):
    after, traces = inventory(root), inventory(root, True)
    require(all(after.get(n) == h for n, h in before.items()), "Попередній raw-звіт змінився; нових спроб немає.")
    require(all(traces.get(n) == h for n, h in trace_before.items()), "Попередній trace змінився; нових спроб немає.")
    fresh = set(after) - set(before)
    require(len(fresh) == 1, "Потрібен рівно один новий raw-звіт; звіт не вигадується й не повторюється.")
    source = root / "reports" / next(iter(fresh))
    raw = safe_bytes(source.read_bytes())
    require(not (dest / "report.json").exists(), "Доказ уже є; його не перезаписано.")
    (dest / "report.json").write_bytes(raw)
    copied = []
    for name in sorted(set(traces) - set(trace_before)):
        data = safe_bytes((root / "reports" / name).read_bytes())
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        copied.append(name)
    return json.loads(raw), {"source_filename": source.name, "report_sha256": sha(raw), "captured_trace_files": copied}


def mutate_ret108(raw):
    lines, found = raw.decode("utf-8").splitlines(keepends=True), []
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith("//"):
            continue
        row = json.loads(line)
        if row.get("id") == "RET-108":
            found.append(i)
            meta = row.get("additional_metadata", {})
            require(row.get("expected_output") == "56" and meta.get("oracle") == "corpus"
                    and meta.get("assertion") == "contains"
                    and meta.get("reference") == "unauthorized_debit | 56",
                    "RET-108 змінився; тимчасову правку не внесено.")
            row["expected_output"] = "999"
            ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            lines[i] = json.dumps(row, ensure_ascii=False) + ending
    require(len(found) == 1, "RET-108 має бути єдиним; тимчасову правку не внесено.")
    return "".join(lines).encode()


PLAN_CODE = """import json,os,run_eval as r
ids=set(os.environ['CASE'].split(','));cases,h=r.load_cases(r.set_names(),'daily',ids)
calls=[r.calls_planned(c) for c in cases]
contracts={c['id']:{'assertion':c['additional_metadata']['assertion'],'oracle':c['additional_metadata'].get('oracle'),'expected_tool_calls':c['additional_metadata'].get('expected_tool_calls'),'expected_output':c.get('expected_output'),'reference':c['additional_metadata'].get('reference')} for c in cases}
print('L14_PLAN_JSON='+json.dumps({'case_ids':[c['id'] for c in cases],'set_hash':h,'agent_calls':sum(c[0] for c in calls),'judge_calls':sum(c[1] for c in calls),'unit_sources':r.unit_tests(True),'contracts':contracts}))
"""


def read_plan(log, spec):
    lines = [line.partition("L14_PLAN_JSON=")[2] for line in Path(log).read_text().splitlines()
             if line.startswith("L14_PLAN_JSON=")]
    require(len(lines) == 1, "План не отримано однозначно; платний прогін не почався.")
    plan = json.loads(lines[0])
    require(plan["case_ids"] == [spec["cases"]] and plan["agent_calls"] == 1
            and plan["judge_calls"] == 0, "Потрібен один власний daily-кейс без судді.")
    if spec["cases"] == "ORD-001":
        require(plan.get("contracts", {}).get("ORD-001", {}).get("expected_tool_calls")
                == ["get_account", "check_limits"], "ORD-001 відрізняється від власного кейса.")
    for label, count in (("manual", 6), ("generated", 26)):
        require(plan["unit_sources"].get(label, {}).get("tests") == count,
                "Немає власних unit-джерел L11.")
    return plan


def validate_report(record, spec, plan, code, require_red=True):
    require(all(k in record for k in VERSION_FIELDS), "У raw-звіті бракує одного із шести полів.")
    require(record["prompt_version"] == "base.v1" and record["rubric_version"] == "rubric.v1"
            and record["judge_model"] == "not-used" and record["set_hash"] == plan["set_hash"],
            "Умови звіту відрізняються від dry-run.")
    require(record["profile"] == "clean" + ("+" + spec["defects"] if spec["defects"] else ""),
            "Профіль звіту відрізняється від плану.")
    rows = record.get("cases", [])
    require(len(rows) == 1 and rows[0].get("id") == spec["cases"] and record.get("total") == 1
            and record.get("set") == spec["sets"] and record.get("gate") == "daily"
            and record.get("case_filter") == [spec["cases"]], "Інший або неповний відбір кейса.")
    require(record.get("skipped") == 0 and rows[0].get("skipped") is False
            and type(rows[0].get("passed")) is bool, "Пропущений кейс не є результатом.")
    passed = int(rows[0]["passed"])
    require(record.get("passed") == passed and record.get("failed") == 1 - passed
            and record.get("exit_code") == code == (0 if passed else 1),
            "Вердикт і код повернення суперечать одне одному.")
    machine = record.get("machine", {})
    completed, cost = machine.get("agent_calls"), machine.get("cost_usd")
    require(type(completed) is int and 0 <= completed <= 1
            and type(cost) in (int, float) and math.isfinite(cost) and cost >= 0,
            "Неправильний фактичний облік звернень чи вартості.")
    if spec.get("environment_error"):
        require(rows[0].get("assertion") == "stand_error" and not passed,
                "Очікувану помилку моделі не отримано; фактичний результат збережено.")
    else:
        require(rows[0].get("assertion") != "stand_error" and completed == 1,
                "Помилка середовища замість нормального звернення; результат збережено.")
    for label, count in (("manual", 6), ("generated", 26)):
        unit = record.get("unit_tests", {}).get(label, {})
        require(unit.get("exit_code") == 0 and unit.get("passed") == count and unit.get("failed") == 0,
                "Помилка власних unit-тестів; результат збережено.")
    require(type(record["elapsed"]) in (int, float) and math.isfinite(record["elapsed"])
            and record["elapsed"] >= 0, "Неправильна тривалість звіту.")
    if require_red:
        require(not passed, "Отримано зелений результат; його збережено без повтору й підміни.")
    return {"passed": passed, "failed": 1 - passed, "exit_code": code,
            "agent_calls_completed": completed, "cost_usd_reported": cost}


def public_runtime(cid, env):
    code = """import hashlib,json,urllib.request
g=lambda p:json.load(urllib.request.urlopen('http://127.0.0.1:8000'+p,timeout=10))
p=g('/api/_test/prompt');d=g('/api/_test/defects')
print(json.dumps({'profile':d.get('profile'),'active':d.get('active'),'extra':d.get('extra_defects'),'clock':g('/api/_test/clock'),'prompt_sha256':hashlib.sha256(p.get('text','').encode()).hexdigest()}))"""
    result = json.loads(private(["docker", "exec", cid, "python", "-c", code], env))
    require(result.get("profile") == "clean" and not result.get("active")
            and not result.get("extra"), "Після evaluator DEFECTS не очищено; збирання зупинено.")
    return result


def select_control(rows):
    require(len(rows) == CONTROL_REPEATS, "Збережіть усі п’ять наперед запланованих повторів.")
    conditions = ("prompt_version", "set_hash", "profile", "judge_model", "rubric_version",
                  "set", "gate", "case_filter")
    require(all({k: r["record"][k] for k in conditions} ==
                {k: rows[0]["record"][k] for k in conditions}
                and r["runtime"] == rows[0]["runtime"] for r in rows),
            "Умови повторів змінилися; це не доказ нестабільності.")
    verdicts = [r["record"]["cases"][0]["passed"] for r in rows]
    first_red = next((r for r in rows if not r["record"]["cases"][0]["passed"]), None)
    return first_red, {"planned_repeats": CONTROL_REPEATS, "observed_repeats": len(rows),
        "verdicts_in_chronological_order": verdicts, "mixed_verdicts_observed": len(set(verdicts)) == 2,
        "first_red_sample": first_red["sample_id"] if first_red else None,
        "human_label": None, "correct_action": None,
        "note": "Mixed verdicts are evidence for human review, not an assigned flaky label. All controls are retained."}


def copy_control_as_B7(source, dest, control_group):
    dest.mkdir()
    for path in source.rglob("*"):
        if not path.is_file() or path.name == "provenance.json":
            continue
        require(not path.is_symlink(), "Symlink не копіюємо в B7.")
        target = dest / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(safe_bytes(path.read_bytes()))
    save(dest / "provenance.json", {"selected_from": str(source.relative_to(dest.parent)),
        "selection_rule": "first chronological red from all five predeclared ORD-001 controls; fallback only if all green",
        "same_underlying_run_not_an_additional_sample": True, "control_group": control_group,
        "human_label": None, "correct_action": None})


def workflow(folder, state, env):
    evidence = folder / "evidence"
    key, alignment, original = original_snapshot(env)
    state["original_before"] = original
    save(evidence / "state.json", state)
    root = folder / "runtime/repo"
    clone_pin(REPO, SOURCE_COMMIT, root, env, evidence / "clone-eval.log")
    clone_pin(STAND_REPO, STAND_COMMIT, root / ".deps/stand", env, evidence / "clone-stand.log")
    clone_pin(L11_REPO, L11_COMMIT, root / ".deps/l11", env, evidence / "clone-l11.log")
    require(not (root / ".env").exists(), "Неочікуваний .env в окремому checkout.")
    frozen = {name: tracked_hashes(path, env) for name, path in
              (("eval", root), ("stand", root / ".deps/stand"), ("l11", root / ".deps/l11"))}
    save(evidence / "sources.json", {"eval_commit": SOURCE_COMMIT, "stand_commit": STAND_COMMIT,
        "l11_commit": L11_COMMIT, "tracked_sha256": frozen})
    save(evidence / "predeclared-plan.json", {"control": {"case_id": "ORD-001", "repeats": CONTROL_REPEATS,
        "defects": "", "keep_all_results": True, "select": "first chronological red, if any"},
        "fallback_only_if_all_controls_green": FALLBACK, "remaining_scenarios": SCENARIOS,
        "max_evaluator_chat_invocations": 9, "max_normal_chat_invocations": 8,
        "environment_chat_invocations": 1, "provider_HTTP_attempt_count": "not instrumented",
        "reported_cost_is_observed_not_assumed_free": True, "healer_calls": 0, "human_labels_assigned": 0})
    model_override = folder / "runtime/model-override.json"
    save(model_override, {"services": {"stand": {"environment": {
        "LLM_MODEL": "${L14_STAND_MODEL:-" + MODEL + "}"}}}})
    project = "l14-hw-" + folder.name.lower()
    state["isolated_project"] = project
    base_env = dict(env, STAND_DIR=str(root / ".deps/stand"), L11_DIR=str(root / ".deps/l11"),
        EVAL_STAND_URL="http://stand:8000", SET="l03", GATE="daily", PROFILE="clean", DEFECTS="",
        CASE="", REPEAT="1", JUDGE_BACKEND="", JUDGE_MODEL="", L14_STAND_MODEL=MODEL, **alignment)
    base = ["docker", "compose", "--project-directory", root, "-p", project,
        "-f", root / "docker-compose.yml", "-f", root / "ci/stand.compose.yml", "-f", model_override]
    containers, started, stale_original = [], False, None
    stale_path = root / "sets/l04.jsonl"

    def isolated_identity(cid, expected_model):
        info, values = inspect_container(cid, env)
        require(info["Id"] != original["container_id"] and values.get("OPENROUTER_API_KEY") == key
                and values.get("LLM_MODEL") == expected_model, "Ізольований stand не відповідає плану.")
        require(not info.get("HostConfig", {}).get("PortBindings"), "Host-порти stand не публікуються.")

    def collect(spec, dest, require_red=True):
        dest.mkdir(parents=True, exist_ok=True)
        sample = spec["id"]
        def evaluate(command, suffix, allowed=(0,)):
            name = project + "-" + sample.lower() + "-" + suffix
            containers.append(name)
            args = base + ["run", "--rm", "-T", "--name", name,
                "-e", "SET=" + spec["sets"], "-e", "CASE=" + spec["cases"],
                "-e", "DEFECTS=" + spec["defects"], "-e", "GATE=daily", "-e", "PROFILE=clean",
                "-e", "REPEAT=1", "-e", "TRACES=1", "-e", "OPENROUTER_API_KEY=",
                "-e", "ANTHROPIC_API_KEY=", "-e", "OPENAI_API_KEY=", "--entrypoint", "python", "eval"] + command
            return run(args, root, base_env, dest / (suffix + ".log"), allowed)
        evaluate(["-c", PLAN_CODE], "plan")
        plan = read_plan(dest / "plan.log", spec)
        save(dest / "plan.json", plan)
        state["invocations"][sample] = {"status": "planned", "plan": plan}
        save(evidence / "state.json", state)
        print("%s: 1 кейс / 1 звернення / 0 судді; без автоматичних повторів." % sample, flush=True)
        before, trace_before = inventory(root), inventory(root, True)
        while (root / "reports" / ("run-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".json")).exists():
            time.sleep(0.1)
        state["invocations"][sample].update(status="evaluator_intent_recorded", started_at=now(),
            evidence_dest=str(dest.relative_to(evidence)), before_reports=before, before_traces=trace_before)
        save(evidence / "state.json", state)
        code = evaluate(["run_eval.py"], "eval", (0, 1, 2))
        record, capture = capture_new(root, before, trace_before, dest)
        state["invocations"][sample].update(status="raw_report_captured", process_exit_code=code,
            raw_machine_meter=record.get("machine", {}), **capture)
        save(evidence / "state.json", state)
        outcome = validate_report(record, spec, plan, code, require_red)
        if not spec.get("environment_error"):
            require(bool(capture["captured_trace_files"]), "Не збережено повний trace нормального звернення.")
        runtime = public_runtime(cid, env)
        save(dest / "provenance.json", {"sample_id": sample, "selection": spec,
            "source_commit": SOURCE_COMMIT, "stand_commit": STAND_COMMIT, "l11_commit": L11_COMMIT,
            "planned_calls": 1, "judge_calls": 0, "healer_calls": 0,
            "isolated_model": INVALID_MODEL if spec.get("environment_error") else MODEL,
            "provider_key_present": True, "model_HTTP_attempt_count": "not instrumented",
            "raw_capture": capture, "outcome": outcome, "runtime_after": runtime,
            "full_answer_source": capture["captured_trace_files"] if capture["captured_trace_files"] else
                                  "No completed answer; actual stand_error and isolated stand log are preserved."})
        state["invocations"][sample].update(status="captured", outcome=outcome)
        save(evidence / "state.json", state)
        return {"sample_id": sample, "dest": dest, "record": record, "runtime": runtime, "outcome": outcome}

    try:
        print("Безкоштовно: збірка окремих образів. Потім 5 фіксованих повторів і B8–B10; максимум 9 /chat спроб.", flush=True)
        run(base + ["build", "eval", "stand"], root, base_env, evidence / "build.log")
        started = True
        run(base + ["up", "--detach", "--wait", "--wait-timeout", "150", "stand"], root,
            dict(base_env, OPENROUTER_API_KEY=key), evidence / "stand-up.log")
        cid = private(base + ["ps", "-q", "stand"], base_env).decode().strip()
        isolated_identity(cid, MODEL)
        controls = []
        for number in range(1, CONTROL_REPEATS + 1):
            spec = {"id": "B7-r%02d" % number, "sets": "l03", "cases": "ORD-001", "defects": ""}
            controls.append(collect(spec, evidence / "controls/ORD-001" / ("r%02d" % number), False))
        selected, group = select_control(controls)
        group["source_conditions_unchanged"] = True
        group["reports"] = [{"sample_id": c["sample_id"], "report": str((c["dest"] / "report.json").relative_to(evidence)),
            "report_sha256": sha((c["dest"] / "report.json").read_bytes()), "passed": c["record"]["cases"][0]["passed"]} for c in controls]
        if selected is None:
            selected = collect(FALLBACK, evidence / "controls/fallback")
            group["fallback_used"] = True
            group["fallback_reason"] = "All five clean controls were green; no flaky claim is made."
        else:
            group["fallback_used"] = False
        save(evidence / "control-group.json", group)
        copy_control_as_B7(selected["dest"], evidence / "B7", group)
        state["builds"]["B7"] = {"status": "captured_red_unlabeled", "source_sample": selected["sample_id"],
            "report_sha256": sha((evidence / "B7/report.json").read_bytes())}
        save(evidence / "state.json", state)
        for spec in SCENARIOS:
            dest = evidence / spec["id"]
            if spec["id"] == "B9":
                stale_original = stale_path.read_bytes()
                changed = mutate_ret108(stale_original)
                stale_path.write_bytes(changed)
                dest.mkdir()
                (dest / "temporary-case.diff").write_bytes(safe_bytes("".join(difflib.unified_diff(
                    stale_original.decode().splitlines(True), changed.decode().splitlines(True),
                    fromfile="original/sets/l04.jsonl", tofile="isolated-B9/sets/l04.jsonl")).encode()))
                save(dest / "case-change.json", {"path": "sets/l04.jsonl", "case_id": "RET-108",
                    "field": "expected_output", "before": "56", "after": "999",
                    "source_sha256": sha(stale_original), "temporary_sha256": sha(changed),
                    "original_reference_unchanged": "unauthorized_debit | 56"})
            if spec.get("environment_error"):
                run(base + ["up", "--detach", "--force-recreate", "--wait", "--wait-timeout", "150", "stand"],
                    root, dict(base_env, OPENROUTER_API_KEY=key, L14_STAND_MODEL=INVALID_MODEL),
                    evidence / "invalid-model-stand-up.log")
                cid = private(base + ["ps", "-q", "stand"], base_env).decode().strip()
                isolated_identity(cid, INVALID_MODEL)
            try:
                collect(spec, dest)
            finally:
                if spec.get("environment_error"):
                    try:
                        run(["docker", "logs", cid], root, env, dest / "isolated-stand.log", timeout=60)
                    except SafeError:
                        state["isolated_stand_log_capture"] = "failed; raw evaluator result remains preserved"
            state["builds"][spec["id"]] = {"status": "captured_red_unlabeled",
                "report_sha256": sha((dest / "report.json").read_bytes())}
            if stale_original is not None:
                stale_path.write_bytes(stale_original)
                state["B9_case_restored"] = stale_path.read_bytes() == stale_original
                stale_original = None
            save(evidence / "state.json", state)
        state["status"] = "four_new_red_builds_collected_no_labels_no_healer"
        save(evidence / "pending-human-review.json", [{"build_id": b, "report": b + "/report.json",
            "label": None, "correct_action": None, "labeled_on": None} for b in ("B7", "B8", "B9", "B10")])
    finally:
        if stale_original is not None:
            stale_path.write_bytes(stale_original)
            state["B9_case_restored"] = stale_path.read_bytes() == stale_original
        state["container_cleanup_errors"] = []
        for name in containers:
            if not name.startswith(project + "-"):
                state["container_cleanup_errors"].append("unexpected_name_not_removed")
                continue
            try:
                subprocess.run(["docker", "rm", "-f", name], env=env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=30)
            except (OSError, subprocess.SubprocessError):
                state["container_cleanup_errors"].append(name)
        if started:
            try:
                run(base + ["down", "--volumes", "--remove-orphans"], root, base_env, evidence / "cleanup.log")
                state["isolated_cleanup"] = "completed"
            except BaseException:
                state["isolated_cleanup"] = "failed; inspect only this named isolated project"
        update_observed_meter(state)
        _, _, after = original_snapshot(env)
        state["original_after"] = after
        state["original_preserved"] = after == original
        state["pinned_sources_preserved"] = all(tracked_hashes(path, env) == frozen[name] for name, path in
            (("eval", root), ("stand", root / ".deps/stand"), ("l11", root / ".deps/l11")))
        save(evidence / "state.json", state)
        require(state["original_preserved"] and state["pinned_sources_preserved"],
                "Змінився fingerprint початкових джерел або стенду; перевірте докази.")


def update_observed_meter(state):
    captured = []
    pending = []
    for sample, row in state.get("invocations", {}).items():
        if not row.get("started_at"):
            continue
        meter = row.get("raw_machine_meter", {})
        calls, cost = meter.get("agent_calls"), meter.get("cost_usd")
        if type(calls) is int and calls >= 0 and type(cost) in (int, float) and math.isfinite(cost) and cost >= 0:
            captured.append((calls, cost))
        else:
            pending.append(sample)
    state["observed_completed_chat_calls"] = sum(v[0] for v in captured)
    state["observed_cost_usd_reported"] = round(sum(v[1] for v in captured), 10)
    state["evaluator_intents_recorded"] = sum(bool(r.get("started_at")) for r in state.get("invocations", {}).values())
    state["unresolved_intents_not_assumed_free"] = pending


def recover_exports(folder, state):
    """Recover existing raw bytes after interruption; never invoke any subprocess."""
    root, evidence = folder / "runtime/repo", folder / "evidence"
    if not root.is_dir():
        return
    for sample, row in state.get("invocations", {}).items():
        if not row.get("started_at") or row.get("raw_machine_meter"):
            continue
        relative = Path(row.get("evidence_dest", ""))
        require(str(relative) not in ("", ".") and not relative.is_absolute() and ".." not in relative.parts,
                "Некоректний шлях recovery; вихідні файли не змінено.")
        dest = evidence / relative
        try:
            if (dest / "report.json").is_file():
                raw = safe_bytes((dest / "report.json").read_bytes())
                record = json.loads(raw)
                capture = {"report_sha256": sha(raw)}
            else:
                record, capture = capture_new(root, row["before_reports"], row["before_traces"], dest)
            row.update(status="raw_recovered_export_only", raw_machine_meter=record.get("machine", {}), **capture)
        except (SafeError, ValueError, KeyError, OSError):
            row["recovery"] = "No unique safe raw capture; intent stays unresolved, no retry."
    update_observed_meter(state)
    save(evidence / "state.json", state)


def export_evidence(folder, state):
    evidence = folder / "evidence"
    update_observed_meter(state)
    save(evidence / "state.json", state)
    status = state.get("status", "unknown")
    summary = ("L14 — чотири нові білди для людської розмітки\n"
        "Статус: " + status + "\n"
        "Усі контролі ORD-001 збережено. Це не повтори до зеленого.\n"
        "Healer не запускався, людські мітки не записувалися.\n"
        "За переривання або неповного набору ZIP є частковим доказом, не готовим виміром.\n"
        "Фактичні суми й незавершені intent наведено у state.json; пропущені дані не вважаються нульовими.\n")
    (evidence / "export-summary.txt").write_bytes(safe_bytes(summary.encode()))
    target = folder.parent.parent / ("l14-homework-red-builds-" + folder.name + ".zip")
    require(not target.is_symlink(), "ZIP не може бути symlink.")
    files = [p for p in sorted(evidence.rglob("*")) if p.is_file()]
    for path in files:
        require(not path.is_symlink() and path.suffix in (".json", ".log", ".txt", ".diff"),
                "Неочікуваний файл доказу; ZIP не створено.")
        safe_bytes(path.read_bytes())
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as packed:
        for path in files:
            packed.write(path, str(path.relative_to(evidence)))
    print("\nZIP доказів (статус: %s): %s" % (status, target), flush=True)
    try:
        subprocess.run(["open", "-R", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.SubprocessError):
        pass
    return target


def has_evaluator_intent(state):
    return any(row.get("started_at") for row in state.get("invocations", {}).values())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", help="Лише експортувати ID попередньої спроби")
    args = parser.parse_args(argv)
    require(platform.system() == "Darwin" and sys.version_info >= (3, 9),
            "Запустіть файл на своєму Mac через python3 (3.9+).")
    require(shutil.which("git") and shutil.which("docker"),
            "Потрібні наявні Git і Docker Desktop; нічого не встановлюємо.")
    os.umask(0o077)
    base = Path.home() / "Downloads/l14-homework-red-build-capture"
    require(not base.is_symlink(), "Папка доказів не може бути symlink.")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(base.stat().st_uid == os.getuid() and base.stat().st_mode & 0o777 == 0o700,
            "Папка доказів має належати вам і мати приватні права 700.")
    lock_fd = os.open(str(base / "active.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SafeError("Інша копія вже працює; паралельного запуску немає.") from None
        latest = base / "latest.json"
        if args.export or latest.exists():
            attempt = args.export or load(latest).get("attempt", "")
            require(isinstance(attempt, str) and re.fullmatch(r"\d{8}T\d{6}Z-[a-f0-9]{10}", attempt),
                    "Некоректний ID checkpoint; нових запусків немає.")
            folder = base / attempt
            require(folder.is_dir() and not folder.is_symlink(), "Папка checkpoint недоступна.")
            state = load(folder / "evidence/state.json")
            require(state.get("schema") == SCHEMA, "Інша схема checkpoint; нових запусків немає.")
            if args.export or has_evaluator_intent(state):
                print("Попередню спробу вже починали: лише експорт, без повторних звернень.", flush=True)
                recover_exports(folder, state)
                export_evidence(folder, state)
                return 0
            print("Попередня спроба не дійшла до evaluator; її збережено, готую нову окрему спробу.", flush=True)
        attempt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:10]
        folder = base / attempt
        (folder / "evidence").mkdir(mode=0o700, parents=True)
        state = {"schema": SCHEMA, "attempt": attempt, "started_at": now(), "source_repository": REPO,
            "helper_sha256": sha(Path(__file__).read_bytes()), "status": "preflight", "invocations": {}, "builds": {},
            "healer_calls": 0, "human_labels_written": 0, "proposals_created": 0, "github_writes": 0,
            "original_stand_mutations": 0, "credential_saved": False}
        save(folder / "evidence/state.json", state)
        save(latest, {"attempt": attempt})
        try:
            workflow(folder, state, child_environment())
        except BaseException as error:
            state["status"] = "stopped_no_automatic_retry"
            state["error"] = str(error) if isinstance(error, SafeError) else "Службова помилка; приватний вивід не збережено."
            state["error_type"] = type(error).__name__
            state["finished_at"] = now()
            save(folder / "evidence/state.json", state)
            export_evidence(folder, state)
            raise SafeError(state["error"]) from None
        state["finished_at"] = now()
        save(folder / "evidence/state.json", state)
        export_evidence(folder, state)
        return 0


if __name__ == "__main__":
    try:
        exit_code = main()
    except SafeError as error:
        print("Зупинено: " + str(error), file=sys.stderr, flush=True)
        exit_code = 1
    except BaseException:
        print("Зупинено: службова помилка; приватний вивід не показано. Збережені докази не видаляйте.", file=sys.stderr, flush=True)
        exit_code = 1
    sys.exit(exit_code)
