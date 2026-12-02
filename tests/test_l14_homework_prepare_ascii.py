import ast
import hashlib
import importlib.util
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
PATH = next(p for p in (ROOT / 'delivery/l14_homework_prepare_ascii.py', ROOT / 'tools/l14_homework_prepare_ascii.py') if p.is_file())
SPEC = importlib.util.spec_from_file_location('l14_preparation_ascii_wrapper', PATH)
W = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(W)


class WrapperTests(unittest.TestCase):
    def modules(self, events, broken=False):
        class SetupError(RuntimeError):
            receipt = None
        def setup(*args, **kwargs):
            events.append('setup')
            if broken:
                raise SetupError('bounded failure')
            return {'status': 'complete', 'repository': 'Leed131/paypilot-dz13', 'secret_name': 'OPENROUTER_API_KEY'}
        secret = types.SimpleNamespace(setup_new_repo_secret=setup, SafeSetupError=SetupError)
        collector = types.SimpleNamespace(save=mock.Mock(), SafeError=RuntimeError)
        def workflow(*args):
            events.append('collect')
            return 0
        collector.workflow = workflow
        def main(args):
            events.append(('args', args))
            return collector.workflow(Path('/not-used'), {}, {})
        collector.main = main
        def load(name, *_):
            return secret if 'secret' in name else collector
        return load, secret, collector

    def test_collection_default_does_not_transmit_key(self):
        events = []
        load, _, collector = self.modules(events)
        with mock.patch.object(W, '_module', side_effect=load), mock.patch.object(W.platform, 'system', return_value='Darwin'), mock.patch('sys.stdout', new=io.StringIO()):
            self.assertEqual(W.main([]), 0)
        self.assertNotIn('setup', events)
        self.assertIn('collect', events)
        collector.save.assert_called_once()

    def test_explicit_secret_setup_precedes_collection_and_receipt(self):
        events = []
        load, _, collector = self.modules(events)
        with mock.patch.object(W, '_module', side_effect=load), mock.patch.object(W.platform, 'system', return_value='Darwin'), mock.patch('sys.stdout', new=io.StringIO()):
            self.assertEqual(W.main(['--configure-ci-secret']), 0)
        self.assertEqual(events[0], 'setup')
        self.assertIn('collect', events)
        self.assertEqual(collector.save.call_count, 2)
        saved = collector.save.call_args_list[-1].args[1]
        self.assertEqual(saved['repository'], 'Leed131/paypilot-dz13')
        self.assertNotIn('key', saved)

    def test_secret_failure_stops_before_collection(self):
        events = []
        load, _, _ = self.modules(events, broken=True)
        with mock.patch.object(W, '_module', side_effect=load), mock.patch.object(W.platform, 'system', return_value='Darwin'), mock.patch('sys.stdout', new=io.StringIO()), mock.patch('sys.stderr', new=io.StringIO()):
            self.assertEqual(W.main(['--configure-ci-secret']), 1)
        self.assertEqual(events, ['setup'])

    def test_export_cannot_be_combined_with_secret_transfer(self):
        with mock.patch.object(W, '_module') as load, mock.patch('sys.stderr', new=io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                W.main(['--export', 'attempt', '--configure-ci-secret'])
        self.assertEqual(caught.exception.code, 2)
        load.assert_not_called()

    def test_tampered_embedded_source_stops_before_execution(self):
        with self.assertRaises(ValueError):
            W._module('not_executed', 'raise AssertionError()', '0' * 64)

    def test_actual_help_entrypoint_exits_zero_without_loading_modules(self):
        result = subprocess.run([sys.executable, str(PATH), '--help'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'--configure-ci-secret', result.stdout)

    def test_delivered_file_is_strictly_ascii(self):
        self.assertTrue(PATH.read_bytes().isascii())

    def test_ascii_conversion_preserves_original_embedded_module_values(self):
        original = next(p for p in (ROOT / 'delivery/l14_homework_prepare.py', ROOT / 'tools/l14_homework_prepare.py') if p.is_file())
        values = {n.targets[0].id: ast.literal_eval(n.value)
                  for n in ast.parse(original.read_text()).body
                  if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                  and n.targets[0].id in {'SECRET_SOURCE', 'COLLECTOR_SOURCE', 'SECRET_SHA', 'COLLECTOR_SHA'}}
        for name, value in values.items():
            self.assertEqual(getattr(W, name), value)

    def test_wrapper_and_embedded_sources_are_python39_compatible(self):
        ast.parse(PATH.read_text(), feature_version=(3, 9))
        for source, expected in [(W.SECRET_SOURCE, W.SECRET_SHA), (W.COLLECTOR_SOURCE, W.COLLECTOR_SHA)]:
            ast.parse(source, feature_version=(3, 9))
            self.assertEqual(hashlib.sha256(source.encode()).hexdigest(), expected)


if __name__ == '__main__':
    unittest.main()
