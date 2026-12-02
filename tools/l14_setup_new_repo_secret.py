#!/usr/bin/env python3
"""Install the existing stand key in the new L14 repository; Python 3.9 stdlib.

No model calls, Actions enablement, source-repository writes or .env access.
The provider key is read from Docker in RAM and supplied to gh through stdin.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


OWNER = "Leed131"
REPOSITORY = "Leed131/paypilot-dz13"
REPOSITORY_ID = 1481274542
ORIGINAL_CONTAINER = "l08-stand-stand-1"
SECRET_NAME = "OPENROUTER_API_KEY"
SCHEMA = "l14-new-repository-secret-setup-v1"


class SafeSetupError(RuntimeError):
    """An intentionally bounded error, carrying only a non-secret receipt."""

    def __init__(self, message, receipt=None):
        super().__init__(message)
        self.receipt = receipt


def require(condition, message):
    if not condition:
        raise SafeSetupError(message)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def child_environment():
    allowed = {
        "HOME", "PATH", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TMPDIR",
        "USER", "LOGNAME", "SHELL", "GH_CONFIG_DIR",
    }
    env = {name: value for name, value in os.environ.items() if name in allowed}
    env.update(GH_HOST="github.com", GH_PROMPT_DISABLED="1", NO_COLOR="1")
    return env


def private_command(args, env, stdin=None, timeout=45, runner=None):
    """Never include child output, subprocess exceptions or stdin in errors."""
    implementation = subprocess.run if runner is None else runner
    try:
        result = implementation(
            list(args), input=stdin, env=env, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=timeout, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise SafeSetupError(
            "Службова команда не завершилась; приватний вивід не збережено."
        ) from None
    require(result.returncode == 0,
            "Службова команда не виконалась; приватний вивід не збережено.")
    require(isinstance(result.stdout, bytes) and len(result.stdout) <= 2_000_000,
            "Неочікуваний приватний вивід; його не збережено.")
    return result.stdout


def json_command(args, env, runner=None, timeout=45):
    raw = private_command(args, env, timeout=timeout, runner=runner)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError, TypeError):
        raise SafeSetupError("Службова відповідь має неочікуваний формат.") from None


def verify_github_identity(env, runner=None):
    user = json_command(["gh", "api", "--hostname", "github.com", "user"], env, runner)
    require(isinstance(user, dict) and user.get("login") == OWNER,
            "GitHub CLI має бути авторизований саме як Leed131.")
    repo = json_command(
        ["gh", "api", "--hostname", "github.com", "repos/" + REPOSITORY], env, runner
    )
    require(isinstance(repo, dict)
            and repo.get("id") == REPOSITORY_ID
            and repo.get("full_name") == REPOSITORY
            and isinstance(repo.get("owner"), dict)
            and repo["owner"].get("login") == OWNER
            and repo.get("html_url") == "https://github.com/" + REPOSITORY,
            "Новий репозиторій не відповідає перевіреній адресі та ID.")
    require(repo.get("private") is False
            and repo.get("visibility", "public") == "public"
            and not repo.get("archived") and not repo.get("disabled"),
            "Потрібен активний публічний репозиторій paypilot-dz13.")
    require(isinstance(repo.get("permissions"), dict)
            and repo["permissions"].get("admin") is True,
            "Для нового репозиторію потрібні права адміністратора.")
    return {"login": OWNER, "repository": REPOSITORY,
            "repository_id": REPOSITORY_ID, "public": True, "admin": True}


def inspect_original(env, runner=None, read_key=False):
    records = json_command(["docker", "inspect", ORIGINAL_CONTAINER], env,
                           runner, timeout=20)
    require(isinstance(records, list) and len(records) == 1,
            "Початковий контейнер не визначено однозначно.")
    info = records[0]
    require(isinstance(info, dict) and info.get("Name") == "/" + ORIGINAL_CONTAINER
            and isinstance(info.get("Id"), str) and info["Id"]
            and isinstance(info.get("State"), dict)
            and info["State"].get("Running") is True
            and isinstance(info.get("Config"), dict),
            "Потрібен запущений початковий контейнер l08-stand-stand-1.")
    config = info["Config"]
    require(isinstance(config.get("Env"), list)
            and all(isinstance(value, str) for value in config["Env"]),
            "Змінні початкового контейнера мають неочікуваний формат.")
    pairs = [value.split("=", 1) for value in config["Env"] if "=" in value]
    values = dict(pairs)
    require(values.get("LLM_PROVIDER") == "openrouter",
            "Початковий стенд має використовувати OpenRouter.")
    key = None
    if read_key:
        matches = [value for name, value in pairs if name == SECRET_NAME]
        require(len(matches) == 1 and len(matches[0]) >= 16
                and matches[0].strip() == matches[0]
                and not any(ord(character) < 32 or ord(character) == 127
                            for character in matches[0]),
                "У початковому контейнері немає однозначного коректного ключа.")
        key = matches[0]
    fingerprint = {
        "container": ORIGINAL_CONTAINER,
        "container_id": info["Id"],
        "config_sha256": hashlib.sha256(json.dumps(
            config, sort_keys=True, ensure_ascii=False
        ).encode("utf-8")).hexdigest(),
        "host_config_sha256": hashlib.sha256(json.dumps(
            info.get("HostConfig", {}), sort_keys=True, ensure_ascii=False
        ).encode("utf-8")).hexdigest(),
        "running": True,
    }
    return fingerprint, key


def confirm_secret(env, runner=None):
    rows = json_command([
        "gh", "secret", "list", "--repo", REPOSITORY,
        "--json", "name,updatedAt",
    ], env, runner)
    require(isinstance(rows, list), "Метадані секретів мають неочікуваний формат.")
    matches = [row for row in rows if isinstance(row, dict)
               and row.get("name") == SECRET_NAME]
    require(len(matches) == 1 and isinstance(matches[0].get("updatedAt"), str),
            "GitHub не підтвердив наявність секрету в новому репозиторії.")
    return {"name": SECRET_NAME, "updated_at": matches[0]["updatedAt"]}


def save_receipt(directory, receipt, key=None):
    directory = Path(directory)
    require(not directory.is_symlink(), "Папка доказу не може бути symlink.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(directory.is_dir(), "Не вдалося створити папку доказу.")
    raw = (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    require(not key or key.encode("utf-8") not in raw,
            "Приватні дані не записано до доказу.")
    target = directory / "secret-setup.json"
    require(not target.is_symlink(), "Файл доказу не може бути symlink.")
    temporary = directory / (".secret-setup-" + uuid.uuid4().hex + ".tmp")
    descriptor = os.open(str(temporary), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(target)
    return target


def setup_new_repo_secret(receipt_dir=None, runner=None, progress=None):
    """Return a non-secret receipt; an injected runner enables offline tests."""
    state = {"schema": SCHEMA, "started_at": utc_now(), "repository": REPOSITORY,
             "repository_id": REPOSITORY_ID, "secret_name": SECRET_NAME,
             "status": "preflight", "secret_set_attempted": False,
             "original_unchanged": None, "models_called": 0,
             "actions_enabled_by_helper": False, "source_repository_writes": 0,
             "dotenv_reads": 0, "key_transport": "RAM -> gh stdin only"}
    env, before, key, error = child_environment(), None, None, None
    emit = (lambda _message: None) if progress is None else progress
    try:
        if runner is None:
            require(shutil.which("gh") is not None,
                    "GitHub CLI gh не знайдено; налаштування не почалося.")
            require(shutil.which("docker") is not None,
                    "Docker CLI не знайдено; налаштування не почалося.")
        emit("Перевіряю обліковий запис і новий репозиторій GitHub…")
        state["github"] = verify_github_identity(env, runner)
        emit("Читаю наявний ключ початкового стенду в пам’ять…")
        before, key = inspect_original(env, runner, read_key=True)
        state["original_before"] = before
        emit("Зберігаю секрет лише в Leed131/paypilot-dz13…")
        state["secret_set_attempted"] = True
        private_command([
            "gh", "secret", "set", SECRET_NAME, "--repo", REPOSITORY,
        ], env, stdin=key.encode("utf-8"), timeout=60, runner=runner)
        state["secret"] = confirm_secret(env, runner)
        state["status"] = "secret_installed"
    except KeyboardInterrupt:
        error = "Налаштування зупинено користувачем; автоматичного повтору немає."
    except SafeSetupError as caught:
        error = str(caught)
    except Exception:
        error = "Налаштування не завершено; приватні подробиці не збережено."
    finally:
        if before is not None:
            emit("Перевіряю, що початковий стенд не змінився…")
            try:
                after, _unused = inspect_original(env, runner, read_key=False)
                state["original_after"] = after
                state["original_unchanged"] = after == before
                if after != before:
                    error = ("Початковий контейнер змінився під час налаштування. "
                             "Зміни контейнера цей helper не виконував; потрібна перевірка.")
            except Exception:
                state["original_unchanged"] = False
                error = ("Не вдалося підтвердити незмінність початкового контейнера; "
                         "потрібна перевірка.")
        state["finished_at"] = utc_now()
        state["status"] = "complete" if error is None else "stopped_no_automatic_retry"
        if error is not None:
            state["error"] = error
        if receipt_dir is not None:
            try:
                state["receipt_path"] = str(Path(receipt_dir) / "secret-setup.json")
                save_receipt(receipt_dir, state, key)
            except Exception:
                error = "Не вдалося зберегти безпечний доказ налаштування."
                state.pop("receipt_path", None)
                state["status"] = "stopped_no_automatic_retry"
                state["error"] = error
        key = None
    if error is not None:
        raise SafeSetupError(error, state) from None
    return state


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt-dir", type=Path)
    args = parser.parse_args(argv)
    directory = args.receipt_dir
    if directory is None:
        suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
        directory = Path.home() / "Downloads" / "l14-dz13-secret-setup" / suffix
    try:
        receipt = setup_new_repo_secret(directory, progress=lambda text: print(text, flush=True))
    except SafeSetupError as error:
        print("Зупинено: " + str(error), file=sys.stderr, flush=True)
        if error.receipt and error.receipt.get("receipt_path"):
            print("Безпечний доказ: " + error.receipt["receipt_path"], flush=True)
        return 1
    print("Готово: OPENROUTER_API_KEY встановлено лише для Leed131/paypilot-dz13.", flush=True)
    print("Початковий стенд незмінний. Actions цей helper не вмикав; моделей не викликав.", flush=True)
    print("Безпечний доказ: " + receipt["receipt_path"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
