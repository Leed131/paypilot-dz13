"""Offline contracts for the new-repository secret setup; no external tools run."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = next(p for p in (ROOT / "bootstrap/l14_setup_new_repo_secret.py", ROOT / "tools/l14_setup_new_repo_secret.py") if p.is_file())
SPEC = importlib.util.spec_from_file_location("l14_setup_new_repo_secret", MODULE_PATH)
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


if __name__ == "__main__":
    unittest.main()
