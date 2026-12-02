"""Offline contracts for the new-repository secret setup; no external tools run."""

import ast
import copy
import hashlib
import io
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
import zipfile
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = next(p for p in (ROOT / "bootstrap/l14_setup_secret_cached_ascii.py", ROOT / "tools/l14_setup_secret_cached_ascii.py") if p.is_file())
SPEC = importlib.util.spec_from_file_location("l14_setup_secret_cached_ascii", MODULE_PATH)
HELPER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HELPER)
DUMMY_KEY = "unit-test-provider-key-1234567890"


def container_info():
    return [{
        "Id": "unit-test-original-container", "Name": "/l08-stand-stand-1",
        "State": {"Running": True},
        "Config": {"Env": ["LLM_PROVIDER=openrouter", "OPENROUTER_API_KEY=" + DUMMY_KEY,
                            "LLM_MODEL=anthropic/claude-haiku-5.5"]},
        "HostConfig": {"NetworkMode": "l08-stand_default"},
    }]


class FakeRunner:
    def __init__(self):
        self.calls = []
        self.login = "Leed131"
        self.repo = {
            "id": 1481274542, "full_name": "Leed131/paypilot-dz13",
            "owner": {"login": "Leed131"},
            "html_url": "https://github.com/Leed131/paypilot-dz13",
            "private": False, "visibility": "public", "archived": False,
            "disabled": False, "permissions": {"admin": True},
        }
        self.before = container_info()
        self.after = copy.deepcopy(self.before)
        self.inspect_calls = 0
        self.set_failure = False
        self.list_failure = False

    def __call__(self, args, **kwargs):
        self.calls.append((list(args), kwargs))
        code = 0
        if args == ["gh", "api", "--hostname", "github.com", "user"]:
            value = {"login": self.login}
        elif args == ["gh", "api", "--hostname", "github.com", "repos/Leed131/paypilot-dz13"]:
            value = self.repo
        elif args == ["docker", "inspect", "l08-stand-stand-1"]:
            value = self.before if self.inspect_calls == 0 else self.after
            self.inspect_calls += 1
        elif args == ["gh", "secret", "set", "OPENROUTER_API_KEY", "--repo", "Leed131/paypilot-dz13"]:
            if self.set_failure:
                return subprocess.CompletedProcess(args, 1, DUMMY_KEY.encode(), DUMMY_KEY.encode())
            return subprocess.CompletedProcess(args, 0, b"", b"")
        elif args == ["gh", "secret", "list", "--repo", "Leed131/paypilot-dz13", "--json", "name,updatedAt"]:
            if self.list_failure:
                raise subprocess.TimeoutExpired(args, 45, output=DUMMY_KEY.encode())
            value = [{"name": "OPENROUTER_API_KEY", "updatedAt": "2026-12-02T21:00:00Z"}]
        else:
            raise AssertionError("Unexpected external command in an offline test: " + repr(args))
        return subprocess.CompletedProcess(args, code, json.dumps(value).encode(), b"")

    def mutations(self):
        return [(args, kwargs) for args, kwargs in self.calls
                if args[:3] == ["gh", "secret", "set"]]


class NewRepoSecretSetupTests(unittest.TestCase):
    def test_key_uses_only_stdin_and_receipt_contains_only_metadata(self):
        runner = FakeRunner()
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.dict(os.environ, {
                "GH_TOKEN": "must-not-pass", "GITHUB_TOKEN": "must-not-pass",
                "OPENROUTER_API_KEY": "must-not-pass",
            }):
                receipt = HELPER.setup_new_repo_secret(folder, runner=runner)
            self.assertEqual(receipt["status"], "complete")
            self.assertTrue(receipt["original_unchanged"])
            mutations = runner.mutations()
            self.assertEqual(len(mutations), 1)
            args, kwargs = mutations[0]
            self.assertEqual(kwargs["input"], DUMMY_KEY.encode())
            self.assertNotIn(DUMMY_KEY, " ".join(args))
            for name in ("GH_TOKEN", "GITHUB_TOKEN", "OPENROUTER_API_KEY"):
                self.assertNotIn(name, kwargs["env"])
            self.assertEqual(kwargs["env"]["GH_HOST"], "github.com")
            raw = (Path(folder) / "secret-setup.json").read_bytes()
            self.assertNotIn(DUMMY_KEY.encode(), raw)
            self.assertEqual(stat.S_IMODE((Path(folder) / "secret-setup.json").stat().st_mode), 0o600)
            self.assertFalse(receipt["actions_enabled_by_helper"])
            self.assertEqual(receipt["models_called"], 0)
            self.assertEqual(receipt["source_repository_writes"], 0)
            self.assertEqual(receipt["dotenv_reads"], 0)
            self.assertTrue(all("paypilot-dz12" not in " ".join(args)
                                for args, _kwargs in runner.calls))

    def test_wrong_github_account_cannot_read_or_install_key(self):
        runner = FakeRunner()
        runner.login = "another-account"
        with self.assertRaises(HELPER.SafeSetupError):
            HELPER.setup_new_repo_secret(runner=runner)
        self.assertEqual(runner.inspect_calls, 0)
        self.assertEqual(runner.mutations(), [])

    def test_wrong_repository_id_private_or_non_admin_cannot_install(self):
        changes = [({"id": 123},), ({"private": True},),
                   ({"permissions": {"admin": False}},)]
        for (change,) in changes:
            with self.subTest(change=change):
                runner = FakeRunner()
                runner.repo.update(change)
                with self.assertRaises(HELPER.SafeSetupError):
                    HELPER.setup_new_repo_secret(runner=runner)
                self.assertEqual(runner.inspect_calls, 0)
                self.assertEqual(runner.mutations(), [])

    def test_missing_original_key_cannot_mutate_github(self):
        runner = FakeRunner()
        runner.before[0]["Config"]["Env"] = ["LLM_PROVIDER=openrouter"]
        with self.assertRaises(HELPER.SafeSetupError):
            HELPER.setup_new_repo_secret(runner=runner)
        self.assertEqual(runner.mutations(), [])

    def test_child_error_with_key_never_enters_error_or_receipt(self):
        runner = FakeRunner()
        runner.set_failure = True
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(HELPER.SafeSetupError) as caught:
                HELPER.setup_new_repo_secret(folder, runner=runner)
            self.assertNotIn(DUMMY_KEY, str(caught.exception))
            receipt = json.loads((Path(folder) / "secret-setup.json").read_text())
            self.assertNotIn(DUMMY_KEY, json.dumps(receipt))
            self.assertEqual(receipt["status"], "stopped_no_automatic_retry")
            self.assertTrue(receipt["secret_set_attempted"])
            self.assertTrue(receipt["original_unchanged"])
            self.assertEqual(len(runner.mutations()), 1)

    def test_changed_original_container_is_not_reported_as_unchanged(self):
        runner = FakeRunner()
        runner.after[0]["Config"]["Env"].append("UNRELATED_CONCURRENT_CHANGE=1")
        with self.assertRaises(HELPER.SafeSetupError) as caught:
            HELPER.setup_new_repo_secret(runner=runner)
        self.assertFalse(caught.exception.receipt["original_unchanged"])
        self.assertEqual(caught.exception.receipt["status"], "stopped_no_automatic_retry")
        self.assertEqual(len(runner.mutations()), 1)

    def test_timeout_after_install_is_bounded_and_still_checks_original(self):
        runner = FakeRunner()
        runner.list_failure = True
        with self.assertRaises(HELPER.SafeSetupError) as caught:
            HELPER.setup_new_repo_secret(runner=runner)
        self.assertNotIn(DUMMY_KEY, str(caught.exception))
        self.assertEqual(runner.inspect_calls, 2)
        self.assertTrue(caught.exception.receipt["original_unchanged"])
        self.assertEqual(len(runner.mutations()), 1)


class CachedGhTests(unittest.TestCase):
    def fixture(self, arch="arm64", member_mode=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        home = Path(temporary.name) / "home"
        folder = home / "Downloads/ci-gate-tools/gh" / ("v" + HELPER.GH_VERSION) / arch
        binary = folder / "bin/gh"
        binary.parent.mkdir(parents=True)
        payload = b"UNIT TEST CLI BINARY -- NEVER EXECUTED"
        binary.write_bytes(payload)
        binary.chmod(0o755)
        archive = folder / ("gh_" + HELPER.GH_VERSION + "_macOS_" + arch + ".zip")
        info = zipfile.ZipInfo("gh_" + HELPER.GH_VERSION + "_macOS_" + arch + "/bin/gh")
        info.external_attr = (stat.S_IFREG | 0o755 if member_mode is None else member_mode) << 16
        with zipfile.ZipFile(archive, "w") as packed:
            packed.writestr(info, payload)
        return home, binary, archive, hashlib.sha256(archive.read_bytes()).hexdigest()

    def version_runner(self, calls, output=None):
        def run(args, **kwargs):
            calls.append((args, kwargs))
            self.assertEqual(args[-1], "--version")
            data = output if output is not None else ("gh version " + HELPER.GH_VERSION + " (fixture)\n").encode()
            return subprocess.CompletedProcess(args, 0, data, b"")
        return run

    def test_existing_official_zip_sha_pins_are_preserved(self):
        self.assertEqual(HELPER.GH_SHA256, {
            "arm64": "22b2b723dfbc69b6022b1b08604ff51c0db5aa8b6774b4ced1a47b8413a995d6",
            "amd64": "f43a04a5ffe0717e2e39d7591cbc50db24c6c38d09d0ea4998be27cd197758e3",
        })

    def test_known_cache_cpu_paths_and_child_only_path(self):
        for cpu, arch in [("arm64", "arm64"), ("aarch64", "arm64"), ("x86_64", "amd64")]:
            with self.subTest(cpu=cpu):
                home, binary, _archive, digest = self.fixture(arch)
                original = {"PATH": "/usr/bin", "HOME": str(home)}
                untouched = dict(original)
                calls = []
                with mock.patch.dict(HELPER.GH_SHA256, {arch: digest}), mock.patch.object(HELPER.shutil, "which", return_value=None):
                    child, receipt = HELPER.resolve_gh(original, home=home, machine=cpu, runner=self.version_runner(calls))
                self.assertEqual(original, untouched)
                self.assertEqual(child["PATH"], str(binary.parent) + os.pathsep + untouched["PATH"])
                self.assertEqual(receipt["architecture"], arch)
                self.assertEqual(receipt["source"], "verified_existing_cache")
                self.assertEqual(calls[0][0], [str(binary), "--version"])

    def test_archive_hash_mismatch_stops_before_execution(self):
        home, _binary, archive, digest = self.fixture()
        archive.write_bytes(b"corrupt cached ZIP")
        calls = []
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), self.assertRaises(HELPER.SafeSetupError):
            HELPER.verified_cached_gh(home, {}, machine="arm64", runner=self.version_runner(calls))
        self.assertEqual(calls, [])

    def test_binary_mismatch_stops_before_execution(self):
        home, binary, _archive, digest = self.fixture()
        binary.write_bytes(b"different executable")
        calls = []
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), self.assertRaises(HELPER.SafeSetupError):
            HELPER.verified_cached_gh(home, {}, machine="arm64", runner=self.version_runner(calls))
        self.assertEqual(calls, [])

    def test_symlink_binary_archive_or_ancestor_is_rejected(self):
        for target in ["binary", "archive", "ancestor"]:
            with self.subTest(target=target):
                home, binary, archive, digest = self.fixture()
                if target == "ancestor":
                    old = binary.parent
                    actual = old.with_name("real-bin")
                    old.rename(actual)
                    old.symlink_to(actual, target_is_directory=True)
                else:
                    path = binary if target == "binary" else archive
                    actual = path.with_name(path.name + ".actual")
                    path.rename(actual)
                    path.symlink_to(actual)
                calls = []
                with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), self.assertRaises(HELPER.SafeSetupError):
                    HELPER.verified_cached_gh(home, {}, machine="arm64", runner=self.version_runner(calls))
                self.assertEqual(calls, [])

    def test_symlink_zip_member_is_rejected(self):
        home, _binary, _archive, digest = self.fixture(member_mode=stat.S_IFLNK | 0o777)
        calls = []
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), self.assertRaises(HELPER.SafeSetupError):
            HELPER.verified_cached_gh(home, {}, machine="arm64", runner=self.version_runner(calls))
        self.assertEqual(calls, [])

    def test_wrong_version_and_unknown_cpu_fail_before_identity_or_key(self):
        home, _binary, _archive, digest = self.fixture()
        calls = []
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), self.assertRaises(HELPER.SafeSetupError):
            HELPER.verified_cached_gh(home, {}, machine="arm64", runner=self.version_runner(calls, b"gh version 2.0.0 (wrong)"))
        self.assertEqual(len(calls), 1)
        calls = []
        with self.assertRaises(HELPER.SafeSetupError):
            HELPER.verified_cached_gh(home, {}, machine="ppc", runner=self.version_runner(calls))
        self.assertEqual(calls, [])

    def test_existing_path_gh_does_not_read_or_modify_cache(self):
        env = {"PATH": "/already/bin"}
        with mock.patch.object(HELPER.shutil, "which", return_value="/already/bin/gh"), mock.patch.object(HELPER, "verified_cached_gh") as cache:
            child, receipt = HELPER.resolve_gh(env)
        self.assertEqual(child, env)
        self.assertIsNot(child, env)
        self.assertEqual(receipt, {"source": "existing_PATH"})
        cache.assert_not_called()

    def test_complete_production_branch_reuses_cache_and_sets_only_new_secret(self):
        home, binary, _archive, digest = self.fixture()
        runner = FakeRunner()
        version_calls = []
        def run(args, **kwargs):
            if args == [str(binary), "--version"]:
                return self.version_runner(version_calls)(args, **kwargs)
            self.assertTrue(kwargs["env"]["PATH"].startswith(str(binary.parent) + os.pathsep))
            if args[0] == "/usr/bin/docker":
                args = ["docker"] + args[1:]
            return runner(args, **kwargs)
        def which(name, path=None):
            return None if name == "gh" else "/usr/bin/docker"
        before_path = os.environ.get("PATH")
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), mock.patch.object(HELPER.platform, "machine", return_value="arm64"), mock.patch.object(HELPER.Path, "home", return_value=home), mock.patch.object(HELPER.shutil, "which", side_effect=which), mock.patch.object(HELPER.subprocess, "run", side_effect=run):
            receipt = HELPER.setup_new_repo_secret()
        self.assertEqual(os.environ.get("PATH"), before_path)
        self.assertEqual(receipt["status"], "complete")
        self.assertEqual(receipt["gh"]["source"], "verified_existing_cache")
        self.assertEqual(len(version_calls), 1)
        self.assertEqual(len(runner.mutations()), 1)
        self.assertTrue(receipt["original_unchanged"])
        self.assertEqual(receipt["models_called"], 0)
        self.assertFalse(any("paypilot-dz12" in " ".join(args) for args, _kw in runner.calls))

    def test_unverified_cached_docker_cannot_be_used(self):
        home, binary, _archive, digest = self.fixture()
        attack = binary.parent / "docker"
        attack.write_bytes(b"UNIT TEST unverified executable")
        attack.chmod(0o755)
        runner = FakeRunner()
        actual_commands, docker_paths = [], []
        def which(name, path=None):
            if name == "gh":
                return None
            if name == "docker":
                docker_paths.append(path)
                return str(attack) if str(binary.parent) in (path or "").split(os.pathsep) else "/trusted/docker"
            return None
        def run(args, **kwargs):
            actual_commands.append(list(args))
            if args == [str(binary), "--version"]:
                return self.version_runner([])(args, **kwargs)
            if args[0] == "docker":
                self.fail("Bare docker would resolve through unverified cached executable")
            if args[0] == "/trusted/docker":
                args = ["docker"] + args[1:]
            return runner(args, **kwargs)
        with mock.patch.dict(HELPER.GH_SHA256, {"arm64": digest}), mock.patch.object(HELPER.platform, "machine", return_value="arm64"), mock.patch.object(HELPER.Path, "home", return_value=home), mock.patch.object(HELPER.shutil, "which", side_effect=which), mock.patch.object(HELPER.subprocess, "run", side_effect=run):
            receipt = HELPER.setup_new_repo_secret()
        self.assertEqual(receipt["status"], "complete")
        self.assertEqual(receipt["docker_resolution"], "original_PATH_pinned_before_gh_cache")
        self.assertEqual(len([c for c in actual_commands if c[0] == "/trusted/docker"]), 2)
        self.assertFalse(any(c[0] == str(attack) for c in actual_commands))
        self.assertTrue(all(str(binary.parent) not in (p or "").split(os.pathsep) for p in docker_paths))

    def test_ascii_python39_and_help_are_safe(self):
        raw = MODULE_PATH.read_bytes()
        self.assertTrue(raw.isascii())
        ast.parse(raw.decode("ascii"), feature_version=(3, 9))
        import sys
        result = subprocess.run([sys.executable, str(MODULE_PATH), "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"--receipt-dir", result.stdout)
        self.assertNotIn(b"collector", result.stderr)


if __name__ == "__main__":
    unittest.main()
