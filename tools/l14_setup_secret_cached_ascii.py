#!/usr/bin/env python3
# -*- coding: ascii -*-
"""Set only the new L14 repository secret; reuse an existing verified gh cache.

No collector, model calls, installation, Actions enablement, old-repo writes or .env access.
The provider key is read from Docker in RAM and supplied to gh through stdin.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import platform
import re
import stat
from pathlib import Path
import shutil
import subprocess
import sys
import uuid
import zipfile


OWNER = "Leed131"
REPOSITORY = "Leed131/paypilot-dz13"
REPOSITORY_ID = 1481274542
ORIGINAL_CONTAINER = "l08-stand-stand-1"
SECRET_NAME = "OPENROUTER_API_KEY"
SCHEMA = "l14-new-repository-secret-setup-cached-gh-v1"
GH_VERSION = "2.106.0"
GH_SHA256 = {
    "arm64": "22b2b723dfbc69b6022b1b08604ff51c0db5aa8b6774b4ced1a47b8413a995d6",
    "amd64": "f43a04a5ffe0717e2e39d7591cbc50db24c6c38d09d0ea4998be27cd197758e3",
}
MAX_CACHED_ARCHIVE_BYTES = 64_000_000
MAX_CACHED_BINARY_BYTES = 128_000_000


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
    env.update(GH_HOST="github.com", GH_PROMPT_DISABLED="1",
               GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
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
            "\u0421\u043b\u0443\u0436\u0431\u043e\u0432\u0430 \u043a\u043e\u043c\u0430\u043d\u0434\u0430 \u043d\u0435 \u0437\u0430\u0432\u0435\u0440\u0448\u0438\u043b\u0430\u0441\u044c; \u043f\u0440\u0438\u0432\u0430\u0442\u043d\u0438\u0439 \u0432\u0438\u0432\u0456\u0434 \u043d\u0435 \u0437\u0431\u0435\u0440\u0435\u0436\u0435\u043d\u043e."
        ) from None
    require(result.returncode == 0,
            "\u0421\u043b\u0443\u0436\u0431\u043e\u0432\u0430 \u043a\u043e\u043c\u0430\u043d\u0434\u0430 \u043d\u0435 \u0432\u0438\u043a\u043e\u043d\u0430\u043b\u0430\u0441\u044c; \u043f\u0440\u0438\u0432\u0430\u0442\u043d\u0438\u0439 \u0432\u0438\u0432\u0456\u0434 \u043d\u0435 \u0437\u0431\u0435\u0440\u0435\u0436\u0435\u043d\u043e.")
    require(isinstance(result.stdout, bytes) and len(result.stdout) <= 2_000_000,
            "\u041d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u043f\u0440\u0438\u0432\u0430\u0442\u043d\u0438\u0439 \u0432\u0438\u0432\u0456\u0434; \u0439\u043e\u0433\u043e \u043d\u0435 \u0437\u0431\u0435\u0440\u0435\u0436\u0435\u043d\u043e.")
    return result.stdout


def json_command(args, env, runner=None, timeout=45):
    raw = private_command(args, env, timeout=timeout, runner=runner)
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError, TypeError):
        raise SafeSetupError("\u0421\u043b\u0443\u0436\u0431\u043e\u0432\u0430 \u0432\u0456\u0434\u043f\u043e\u0432\u0456\u0434\u044c \u043c\u0430\u0454 \u043d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u0444\u043e\u0440\u043c\u0430\u0442.") from None


def _cached_regular(path, home, maximum):
    """Reject symlink files or ancestors without altering the existing cache."""
    require(not home.is_symlink() and home.is_dir(),
            "\u041f\u0430\u043f\u043a\u0430 \u043a\u043e\u0440\u0438\u0441\u0442\u0443\u0432\u0430\u0447\u0430 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430 \u0430\u0431\u043e \u0454 symlink.")
    require(home.resolve() in path.resolve().parents,
            "\u0428\u043b\u044f\u0445 \u043a\u0435\u0448\u0443 \u0432\u0438\u0445\u043e\u0434\u0438\u0442\u044c \u0437\u0430 \u043f\u0430\u043f\u043a\u0443 \u043a\u043e\u0440\u0438\u0441\u0442\u0443\u0432\u0430\u0447\u0430.")
    relative = path.relative_to(home)
    cursor = home
    for part in relative.parts:
        cursor = cursor / part
        require(not cursor.is_symlink(), "Symlink \u0443 \u043a\u0435\u0448\u0456 gh \u043d\u0435 \u0434\u043e\u0437\u0432\u043e\u043b\u0435\u043d\u043e.")
    require(path.is_file() and stat.S_ISREG(path.stat().st_mode)
            and 0 < path.stat().st_size <= maximum,
            "\u041f\u0435\u0440\u0435\u0432\u0456\u0440\u0435\u043d\u0438\u0439 \u043a\u0435\u0448 gh \u0432\u0456\u0434\u0441\u0443\u0442\u043d\u0456\u0439 \u0430\u0431\u043e \u043c\u0430\u0454 \u043d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u0440\u043e\u0437\u043c\u0456\u0440.")


def verified_cached_gh(home, env, machine=None, runner=None):
    """Reuse a pinned existing ZIP and matching binary; never install/download."""
    home = Path(home)
    cpu = platform.machine() if machine is None else machine
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64", "amd64": "amd64"}.get(cpu.lower())
    require(arch in GH_SHA256, "\u0426\u044e \u0430\u0440\u0445\u0456\u0442\u0435\u043a\u0442\u0443\u0440\u0443 Mac \u043d\u0435 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0435\u043d\u043e.")
    folder = home / "Downloads" / "ci-gate-tools" / "gh" / ("v" + GH_VERSION) / arch
    archive = folder / ("gh_" + GH_VERSION + "_macOS_" + arch + ".zip")
    binary = folder / "bin" / "gh"
    _cached_regular(archive, home, MAX_CACHED_ARCHIVE_BYTES)
    _cached_regular(binary, home, MAX_CACHED_BINARY_BYTES)
    raw = archive.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == GH_SHA256[arch],
            "SHA-256 \u043a\u0435\u0448\u043e\u0432\u0430\u043d\u043e\u0433\u043e \u043e\u0444\u0456\u0446\u0456\u0439\u043d\u043e\u0433\u043e gh ZIP \u043d\u0435 \u0437\u0431\u0456\u0433\u0430\u0454\u0442\u044c\u0441\u044f.")
    try:
        with zipfile.ZipFile(archive) as packed:
            members = [item for item in packed.infolist()
                       if re.fullmatch(r"gh_[^/]+/bin/gh", item.filename)]
            require(len(members) == 1, "\u041d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u0441\u043a\u043b\u0430\u0434 \u043e\u0444\u0456\u0446\u0456\u0439\u043d\u043e\u0433\u043e gh ZIP.")
            item = members[0]
            require(stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
                    and 0 < item.file_size <= MAX_CACHED_BINARY_BYTES,
                    "gh \u0443 ZIP \u043d\u0435 \u0454 \u0437\u0432\u0438\u0447\u0430\u0439\u043d\u0438\u043c \u043e\u0431\u043c\u0435\u0436\u0435\u043d\u0438\u043c \u0444\u0430\u0439\u043b\u043e\u043c.")
            expected = packed.read(item)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
        raise SafeSetupError("\u041d\u0435 \u0432\u0434\u0430\u043b\u043e\u0441\u044f \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0438\u0442\u0438 \u043a\u0435\u0448 ZIP; \u043d\u0456\u0447\u043e\u0433\u043e \u043d\u0435 \u0432\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u043e.") from None
    actual = binary.read_bytes()
    require(actual == expected, "\u041d\u0430\u044f\u0432\u043d\u0438\u0439 gh \u0432\u0456\u0434\u0440\u0456\u0437\u043d\u044f\u0454\u0442\u044c\u0441\u044f \u0432\u0456\u0434 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0435\u043d\u043e\u0433\u043e ZIP.")
    require(os.access(str(binary), os.X_OK), "\u041d\u0430\u044f\u0432\u043d\u0438\u0439 gh \u043d\u0435 \u043c\u0430\u0454 \u043f\u0440\u0430\u0432\u0430 \u0432\u0438\u043a\u043e\u043d\u0430\u043d\u043d\u044f.")
    output = private_command([str(binary), "--version"], env, runner=runner)
    require(output.startswith(("gh version " + GH_VERSION + " ").encode()),
            "\u0412\u0435\u0440\u0441\u0456\u044f \u043d\u0430\u044f\u0432\u043d\u043e\u0433\u043e gh \u043d\u0435 \u0437\u0431\u0456\u0433\u0430\u0454\u0442\u044c\u0441\u044f.")
    return binary, {"source": "verified_existing_cache", "version": GH_VERSION,
                    "architecture": arch, "archive_sha256": GH_SHA256[arch],
                    "binary_sha256": hashlib.sha256(actual).hexdigest()}


def resolve_gh(env, home=None, machine=None, runner=None):
    """Return a child-only environment; the process PATH/auth are untouched."""
    child = dict(env)
    found = shutil.which("gh", path=child.get("PATH", ""))
    if found:
        return child, {"source": "existing_PATH"}
    binary, receipt = verified_cached_gh(
        Path.home() if home is None else home, child, machine=machine, runner=runner)
    child["PATH"] = str(binary.parent) + os.pathsep + child.get("PATH", "")
    return child, receipt


def verify_github_identity(env, runner=None):
    user = json_command(["gh", "api", "--hostname", "github.com", "user"], env, runner)
    require(isinstance(user, dict) and user.get("login") == OWNER,
            "GitHub CLI \u043c\u0430\u0454 \u0431\u0443\u0442\u0438 \u0430\u0432\u0442\u043e\u0440\u0438\u0437\u043e\u0432\u0430\u043d\u0438\u0439 \u0441\u0430\u043c\u0435 \u044f\u043a Leed131.")
    repo = json_command(
        ["gh", "api", "--hostname", "github.com", "repos/" + REPOSITORY], env, runner
    )
    require(isinstance(repo, dict)
            and repo.get("id") == REPOSITORY_ID
            and repo.get("full_name") == REPOSITORY
            and isinstance(repo.get("owner"), dict)
            and repo["owner"].get("login") == OWNER
            and repo.get("html_url") == "https://github.com/" + REPOSITORY,
            "\u041d\u043e\u0432\u0438\u0439 \u0440\u0435\u043f\u043e\u0437\u0438\u0442\u043e\u0440\u0456\u0439 \u043d\u0435 \u0432\u0456\u0434\u043f\u043e\u0432\u0456\u0434\u0430\u0454 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u0435\u043d\u0456\u0439 \u0430\u0434\u0440\u0435\u0441\u0456 \u0442\u0430 ID.")
    require(repo.get("private") is False
            and repo.get("visibility", "public") == "public"
            and not repo.get("archived") and not repo.get("disabled"),
            "\u041f\u043e\u0442\u0440\u0456\u0431\u0435\u043d \u0430\u043a\u0442\u0438\u0432\u043d\u0438\u0439 \u043f\u0443\u0431\u043b\u0456\u0447\u043d\u0438\u0439 \u0440\u0435\u043f\u043e\u0437\u0438\u0442\u043e\u0440\u0456\u0439 paypilot-dz13.")
    require(isinstance(repo.get("permissions"), dict)
            and repo["permissions"].get("admin") is True,
            "\u0414\u043b\u044f \u043d\u043e\u0432\u043e\u0433\u043e \u0440\u0435\u043f\u043e\u0437\u0438\u0442\u043e\u0440\u0456\u044e \u043f\u043e\u0442\u0440\u0456\u0431\u043d\u0456 \u043f\u0440\u0430\u0432\u0430 \u0430\u0434\u043c\u0456\u043d\u0456\u0441\u0442\u0440\u0430\u0442\u043e\u0440\u0430.")
    return {"login": OWNER, "repository": REPOSITORY,
            "repository_id": REPOSITORY_ID, "public": True, "admin": True}


def inspect_original(env, runner=None, read_key=False, docker_command="docker"):
    records = json_command([docker_command, "inspect", ORIGINAL_CONTAINER], env,
                           runner, timeout=20)
    require(isinstance(records, list) and len(records) == 1,
            "\u041f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440 \u043d\u0435 \u0432\u0438\u0437\u043d\u0430\u0447\u0435\u043d\u043e \u043e\u0434\u043d\u043e\u0437\u043d\u0430\u0447\u043d\u043e.")
    info = records[0]
    require(isinstance(info, dict) and info.get("Name") == "/" + ORIGINAL_CONTAINER
            and isinstance(info.get("Id"), str) and info["Id"]
            and isinstance(info.get("State"), dict)
            and info["State"].get("Running") is True
            and isinstance(info.get("Config"), dict),
            "\u041f\u043e\u0442\u0440\u0456\u0431\u0435\u043d \u0437\u0430\u043f\u0443\u0449\u0435\u043d\u0438\u0439 \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440 l08-stand-stand-1.")
    config = info["Config"]
    require(isinstance(config.get("Env"), list)
            and all(isinstance(value, str) for value in config["Env"]),
            "\u0417\u043c\u0456\u043d\u043d\u0456 \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u043e\u0433\u043e \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440\u0430 \u043c\u0430\u044e\u0442\u044c \u043d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u0444\u043e\u0440\u043c\u0430\u0442.")
    pairs = [value.split("=", 1) for value in config["Env"] if "=" in value]
    values = dict(pairs)
    require(values.get("LLM_PROVIDER") == "openrouter",
            "\u041f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u0441\u0442\u0435\u043d\u0434 \u043c\u0430\u0454 \u0432\u0438\u043a\u043e\u0440\u0438\u0441\u0442\u043e\u0432\u0443\u0432\u0430\u0442\u0438 OpenRouter.")
    key = None
    if read_key:
        matches = [value for name, value in pairs if name == SECRET_NAME]
        require(len(matches) == 1 and len(matches[0]) >= 16
                and matches[0].strip() == matches[0]
                and not any(ord(character) < 32 or ord(character) == 127
                            for character in matches[0]),
                "\u0423 \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u043e\u043c\u0443 \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440\u0456 \u043d\u0435\u043c\u0430\u0454 \u043e\u0434\u043d\u043e\u0437\u043d\u0430\u0447\u043d\u043e\u0433\u043e \u043a\u043e\u0440\u0435\u043a\u0442\u043d\u043e\u0433\u043e \u043a\u043b\u044e\u0447\u0430.")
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
    require(isinstance(rows, list), "\u041c\u0435\u0442\u0430\u0434\u0430\u043d\u0456 \u0441\u0435\u043a\u0440\u0435\u0442\u0456\u0432 \u043c\u0430\u044e\u0442\u044c \u043d\u0435\u043e\u0447\u0456\u043a\u0443\u0432\u0430\u043d\u0438\u0439 \u0444\u043e\u0440\u043c\u0430\u0442.")
    matches = [row for row in rows if isinstance(row, dict)
               and row.get("name") == SECRET_NAME]
    require(len(matches) == 1 and isinstance(matches[0].get("updatedAt"), str),
            "GitHub \u043d\u0435 \u043f\u0456\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0432 \u043d\u0430\u044f\u0432\u043d\u0456\u0441\u0442\u044c \u0441\u0435\u043a\u0440\u0435\u0442\u0443 \u0432 \u043d\u043e\u0432\u043e\u043c\u0443 \u0440\u0435\u043f\u043e\u0437\u0438\u0442\u043e\u0440\u0456\u0457.")
    return {"name": SECRET_NAME, "updated_at": matches[0]["updatedAt"]}


def save_receipt(directory, receipt, key=None):
    directory = Path(directory)
    require(not directory.is_symlink(), "\u041f\u0430\u043f\u043a\u0430 \u0434\u043e\u043a\u0430\u0437\u0443 \u043d\u0435 \u043c\u043e\u0436\u0435 \u0431\u0443\u0442\u0438 symlink.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(directory.is_dir(), "\u041d\u0435 \u0432\u0434\u0430\u043b\u043e\u0441\u044f \u0441\u0442\u0432\u043e\u0440\u0438\u0442\u0438 \u043f\u0430\u043f\u043a\u0443 \u0434\u043e\u043a\u0430\u0437\u0443.")
    raw = (json.dumps(receipt, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    require(not key or key.encode("utf-8") not in raw,
            "\u041f\u0440\u0438\u0432\u0430\u0442\u043d\u0456 \u0434\u0430\u043d\u0456 \u043d\u0435 \u0437\u0430\u043f\u0438\u0441\u0430\u043d\u043e \u0434\u043e \u0434\u043e\u043a\u0430\u0437\u0443.")
    target = directory / "secret-setup.json"
    require(not target.is_symlink(), "\u0424\u0430\u0439\u043b \u0434\u043e\u043a\u0430\u0437\u0443 \u043d\u0435 \u043c\u043e\u0436\u0435 \u0431\u0443\u0442\u0438 symlink.")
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
    docker_command = "docker"
    emit = (lambda _message: None) if progress is None else progress
    try:
        if runner is None:
            # Pin Docker from the original PATH before adding the gh-only cache.
            found_docker = shutil.which("docker", path=env.get("PATH", ""))
            require(found_docker is not None, "Docker CLI is unavailable; setup did not start.")
            docker_command = str(Path(found_docker).resolve())
            env, state["gh"] = resolve_gh(env)
            state["docker_resolution"] = "original_PATH_pinned_before_gh_cache"
        emit("\u041f\u0435\u0440\u0435\u0432\u0456\u0440\u044f\u044e \u043e\u0431\u043b\u0456\u043a\u043e\u0432\u0438\u0439 \u0437\u0430\u043f\u0438\u0441 \u0456 \u043d\u043e\u0432\u0438\u0439 \u0440\u0435\u043f\u043e\u0437\u0438\u0442\u043e\u0440\u0456\u0439 GitHub\u2026")
        state["github"] = verify_github_identity(env, runner)
        emit("\u0427\u0438\u0442\u0430\u044e \u043d\u0430\u044f\u0432\u043d\u0438\u0439 \u043a\u043b\u044e\u0447 \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u043e\u0433\u043e \u0441\u0442\u0435\u043d\u0434\u0443 \u0432 \u043f\u0430\u043c\u2019\u044f\u0442\u044c\u2026")
        before, key = inspect_original(env, runner, read_key=True, docker_command=docker_command)
        state["original_before"] = before
        emit("\u0417\u0431\u0435\u0440\u0456\u0433\u0430\u044e \u0441\u0435\u043a\u0440\u0435\u0442 \u043b\u0438\u0448\u0435 \u0432 Leed131/paypilot-dz13\u2026")
        state["secret_set_attempted"] = True
        private_command([
            "gh", "secret", "set", SECRET_NAME, "--repo", REPOSITORY,
        ], env, stdin=key.encode("utf-8"), timeout=60, runner=runner)
        state["secret"] = confirm_secret(env, runner)
        state["status"] = "secret_installed"
    except KeyboardInterrupt:
        error = "\u041d\u0430\u043b\u0430\u0448\u0442\u0443\u0432\u0430\u043d\u043d\u044f \u0437\u0443\u043f\u0438\u043d\u0435\u043d\u043e \u043a\u043e\u0440\u0438\u0441\u0442\u0443\u0432\u0430\u0447\u0435\u043c; \u0430\u0432\u0442\u043e\u043c\u0430\u0442\u0438\u0447\u043d\u043e\u0433\u043e \u043f\u043e\u0432\u0442\u043e\u0440\u0443 \u043d\u0435\u043c\u0430\u0454."
    except SafeSetupError as caught:
        error = str(caught)
    except Exception:
        error = "\u041d\u0430\u043b\u0430\u0448\u0442\u0443\u0432\u0430\u043d\u043d\u044f \u043d\u0435 \u0437\u0430\u0432\u0435\u0440\u0448\u0435\u043d\u043e; \u043f\u0440\u0438\u0432\u0430\u0442\u043d\u0456 \u043f\u043e\u0434\u0440\u043e\u0431\u0438\u0446\u0456 \u043d\u0435 \u0437\u0431\u0435\u0440\u0435\u0436\u0435\u043d\u043e."
    finally:
        if before is not None:
            emit("\u041f\u0435\u0440\u0435\u0432\u0456\u0440\u044f\u044e, \u0449\u043e \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u0441\u0442\u0435\u043d\u0434 \u043d\u0435 \u0437\u043c\u0456\u043d\u0438\u0432\u0441\u044f\u2026")
            try:
                after, _unused = inspect_original(env, runner, read_key=False, docker_command=docker_command)
                state["original_after"] = after
                state["original_unchanged"] = after == before
                if after != before:
                    error = ("\u041f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440 \u0437\u043c\u0456\u043d\u0438\u0432\u0441\u044f \u043f\u0456\u0434 \u0447\u0430\u0441 \u043d\u0430\u043b\u0430\u0448\u0442\u0443\u0432\u0430\u043d\u043d\u044f. "
                             "\u0417\u043c\u0456\u043d\u0438 \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440\u0430 \u0446\u0435\u0439 helper \u043d\u0435 \u0432\u0438\u043a\u043e\u043d\u0443\u0432\u0430\u0432; \u043f\u043e\u0442\u0440\u0456\u0431\u043d\u0430 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u043a\u0430.")
            except Exception:
                state["original_unchanged"] = False
                error = ("\u041d\u0435 \u0432\u0434\u0430\u043b\u043e\u0441\u044f \u043f\u0456\u0434\u0442\u0432\u0435\u0440\u0434\u0438\u0442\u0438 \u043d\u0435\u0437\u043c\u0456\u043d\u043d\u0456\u0441\u0442\u044c \u043f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u043e\u0433\u043e \u043a\u043e\u043d\u0442\u0435\u0439\u043d\u0435\u0440\u0430; "
                         "\u043f\u043e\u0442\u0440\u0456\u0431\u043d\u0430 \u043f\u0435\u0440\u0435\u0432\u0456\u0440\u043a\u0430.")
        state["finished_at"] = utc_now()
        state["status"] = "complete" if error is None else "stopped_no_automatic_retry"
        if error is not None:
            state["error"] = error
        if receipt_dir is not None:
            try:
                state["receipt_path"] = str(Path(receipt_dir) / "secret-setup.json")
                save_receipt(receipt_dir, state, key)
            except Exception:
                error = "\u041d\u0435 \u0432\u0434\u0430\u043b\u043e\u0441\u044f \u0437\u0431\u0435\u0440\u0435\u0433\u0442\u0438 \u0431\u0435\u0437\u043f\u0435\u0447\u043d\u0438\u0439 \u0434\u043e\u043a\u0430\u0437 \u043d\u0430\u043b\u0430\u0448\u0442\u0443\u0432\u0430\u043d\u043d\u044f."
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
        directory = Path.home() / "Downloads" / "l14-dz13-secret-setup-cached" / suffix
    try:
        receipt = setup_new_repo_secret(directory, progress=lambda text: print(text, flush=True))
    except SafeSetupError as error:
        print("\u0417\u0443\u043f\u0438\u043d\u0435\u043d\u043e: " + str(error), file=sys.stderr, flush=True)
        if error.receipt and error.receipt.get("receipt_path"):
            print("\u0411\u0435\u0437\u043f\u0435\u0447\u043d\u0438\u0439 \u0434\u043e\u043a\u0430\u0437: " + error.receipt["receipt_path"], flush=True)
        return 1
    print("\u0413\u043e\u0442\u043e\u0432\u043e: OPENROUTER_API_KEY \u0432\u0441\u0442\u0430\u043d\u043e\u0432\u043b\u0435\u043d\u043e \u043b\u0438\u0448\u0435 \u0434\u043b\u044f Leed131/paypilot-dz13.", flush=True)
    print("\u041f\u043e\u0447\u0430\u0442\u043a\u043e\u0432\u0438\u0439 \u0441\u0442\u0435\u043d\u0434 \u043d\u0435\u0437\u043c\u0456\u043d\u043d\u0438\u0439. Actions \u0446\u0435\u0439 helper \u043d\u0435 \u0432\u043c\u0438\u043a\u0430\u0432; \u043c\u043e\u0434\u0435\u043b\u0435\u0439 \u043d\u0435 \u0432\u0438\u043a\u043b\u0438\u043a\u0430\u0432.", flush=True)
    print("\u0411\u0435\u0437\u043f\u0435\u0447\u043d\u0438\u0439 \u0434\u043e\u043a\u0430\u0437: " + receipt["receipt_path"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
