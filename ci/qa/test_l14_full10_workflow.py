"""Offline regression checks for the paid-intent and evidence boundary."""
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import yaml

WORKFLOW = next(p / '.github/workflows/l14-full10-measure.yml' for p in Path(__file__).resolve().parents if (p / '.github/workflows/l14-full10-measure.yml').is_file())
DATA = yaml.safe_load(WORKFLOW.read_text())
STEPS = DATA['jobs']['measure']['steps']
PREFLIGHT = next(s['run'] for s in STEPS if s.get('id') == 'once').split("python3 - <<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]
ARCHIVE = next(s['run'] for s in STEPS if s.get('id') == 'artifact_guard').split("python3 - <<'PY'\n", 1)[1].rsplit('\nPY', 1)[0]

@contextlib.contextmanager
def cwd(path):
    previous = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(previous)

class WorkflowBoundary(unittest.TestCase):
    def environment(self):
        return {'GITHUB_REPOSITORY': 'Leed131/paypilot-dz13', 'GITHUB_REF': 'refs/heads/main',
                'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_RUN_ID': '123', 'GITHUB_SHA': 'a' * 40,
                'GITHUB_TOKEN': 'fake-read-only-token', 'L14_MEASUREMENT_ID': 'full10-20261202-01',
                'L14_TRUSTED_COMMIT': 'e1783e997f7712d44f02bf30b560907a8381be41',
                'L14_LABELS_COMMIT': 'b' * 40}

    def runs(self, count=1):
        return {'total_count': count, 'workflow_runs': [
            {'id': 123, 'event': 'workflow_dispatch', 'head_branch': 'main', 'head_sha': 'a' * 40}
        ]}

    def preflight(self, data, overrides=None):
        env = self.environment()
        env.update(overrides or {})
        with tempfile.TemporaryDirectory() as name, cwd(name), patch.dict(os.environ, env, clear=True), \
             patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(data).encode())), \
             contextlib.redirect_stdout(io.StringIO()):
            exec(compile(PREFLIGHT, '<preflight>', 'exec'), {})
            return json.loads(Path('_l14-full10-preflight.json').read_text())

    def test_only_manual_main_first_attempt_read_only(self):
        trigger = DATA.get('on', DATA.get(True))
        self.assertEqual(set(trigger), {'workflow_dispatch'})
        self.assertEqual(DATA['permissions'], {'contents': 'read', 'actions': 'read'})
        self.assertFalse(DATA['concurrency']['cancel-in-progress'])
        self.assertIn('github.run_attempt == 1', DATA['jobs']['measure']['if'])
        for step in STEPS:
            if 'actions/checkout@' in step.get('uses', ''):
                self.assertIs(step['with']['persist-credentials'], False)
        model_step = next(s for s in STEPS if 'l14_compute.py calibrate' in s.get('run', ''))
        self.assertEqual(model_step['env']['GH_TOKEN'], '')
        self.assertEqual(model_step['env']['GITHUB_TOKEN'], '')
        self.assertEqual(model_step['env']['L14_ALLOW_CALIBRATION'], 'explicit-once')
        self.assertNotIn('continue-on-error', WORKFLOW.read_text())
        self.assertNotIn('|| true', WORKFLOW.read_text())

    def test_first_intent_is_accepted_and_metered(self):
        receipt = self.preflight(self.runs())
        self.assertEqual(receipt['logical_calls_planned'], 20)
        self.assertEqual(receipt['provider_http_attempts_maximum'], 80)
        self.assertEqual(receipt['prior_runs'], 0)

    def test_second_intent_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.preflight(self.runs(count=2))

    def test_missing_or_ambiguous_history_is_rejected(self):
        for data in ({}, {'total_count': 0, 'workflow_runs': []}, {'total_count': 1, 'workflow_runs': []}):
            with self.subTest(data=data), self.assertRaises(AssertionError):
                self.preflight(data)

    def test_wrong_current_run_is_rejected(self):
        data = self.runs()
        data['workflow_runs'][0]['id'] = 122
        with self.assertRaises(AssertionError):
            self.preflight(data)

    def test_wrong_source_commit_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.preflight(self.runs(), {'GITHUB_SHA': 'c' * 40})

    def test_rerun_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.preflight(self.runs(), {'GITHUB_RUN_ATTEMPT': '2'})

    def test_wrong_repository_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.preflight(self.runs(), {'GITHUB_REPOSITORY': 'Leed131/paypilot-dz12'})

    def test_inline_python_parses(self):
        compile(PREFLIGHT, '<preflight>', 'exec')
        compile(ARCHIVE, '<archive>', 'exec')

    def artifact(self, setup):
        with tempfile.TemporaryDirectory() as name, cwd(name), patch.dict(os.environ, self.environment(), clear=True), \
             contextlib.redirect_stdout(io.StringIO()):
            Path('_l14-full10-preflight.json').write_text('{}\n')
            Path('_l14-full10-bundle').mkdir()
            Path('_l14-full10-bundle/input-manifest.json').write_text('{}\n')
            Path('_l14-full10-output').mkdir()
            setup()
            exec(compile(ARCHIVE, '<archive>', 'exec'), {})
            identity = json.loads(Path('_l14-full10-artifact/artifact-identity.json').read_text())
            copied = {str(p.relative_to('_l14-full10-artifact')): p.read_bytes()
                      for p in Path('_l14-full10-artifact').rglob('*') if p.is_file()}
            return identity, copied

    def test_partial_provider_attempt_is_preserved(self):
        identity, copied = self.artifact(lambda: Path('_l14-full10-output/attempt.json').write_text('{"status":"stopped"}\n'))
        self.assertTrue(identity['contains_partial_output'])
        self.assertEqual(copied['_l14-full10-output/attempt.json'], b'{"status":"stopped"}\n')
        self.assertEqual(len(identity['files']), 3)

    def test_complete_scored_attempt_is_identified(self):
        identity, _ = self.artifact(lambda: Path('_l14-full10-output/score.json').write_text('{}\n'))
        self.assertFalse(identity['contains_partial_output'])

    def test_credential_prefix_blocks_upload(self):
        with self.assertRaises(AssertionError):
            self.artifact(lambda: Path('_l14-full10-output/provider.txt').write_text('sk-or-v1-fake'))

    def test_symlink_blocks_upload(self):
        with self.assertRaises(AssertionError):
            self.artifact(lambda: Path('_l14-full10-output/alias.json').symlink_to('../_l14-full10-preflight.json'))

if __name__ == '__main__':
    unittest.main()
