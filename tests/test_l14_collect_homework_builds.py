import ast
import copy
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = next(p for p in (ROOT / 'collector/l14_collect_homework_builds.py', ROOT / 'tools/l14_collect_homework_builds.py') if p.is_file())
SPEC = importlib.util.spec_from_file_location('homework_collector', COLLECTOR)
C = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(C)
SOURCE = ROOT if (ROOT / 'sets/l04.jsonl').is_file() else ROOT.parent / 'ci-gate-homework-work/repo'
TMP = ROOT / 'test-temp'
TMP.mkdir(exist_ok=True)


def report(spec, passed=False):
    environment = spec.get('environment_error', False)
    return {'prompt_version': 'base.v1', 'set_hash': 'hash-' + spec['cases'],
        'profile': 'clean' + ('+' + spec['defects'] if spec['defects'] else ''),
        'judge_model': 'not-used', 'rubric_version': 'rubric.v1', 'elapsed': 0.1,
        'set': spec['sets'], 'gate': 'daily', 'case_filter': [spec['cases']],
        'total': 1, 'skipped': 0, 'passed': int(passed), 'failed': int(not passed),
        'exit_code': 0 if passed else 1,
        'machine': {'agent_calls': 0 if environment else 1, 'cost_usd': 0.0007 if environment else 0.001},
        'unit_tests': {'manual': {'exit_code': 0, 'passed': 6, 'failed': 0},
                       'generated': {'exit_code': 0, 'passed': 26, 'failed': 0}},
        'cases': [{'id': spec['cases'], 'passed': passed, 'skipped': False,
            'assertion': 'stand_error' if environment else 'exact_tool_calls', 'answer': 'short report answer'}]}


class FakeRuntime:
    def __init__(self, controls=(True, False, True, True, False), green_at=None,
                 fail_at=None, fail_after_raw=False):
        self.controls = controls
        self.green_at, self.fail_at, self.fail_after_raw = green_at, fail_at, fail_after_raw
        self.model = C.MODEL
        self.calls, self.stand_envs, self.down = [], [], False
        self.serial = 0

    def clone(self, repo, commit, dest, env, log):
        dest.mkdir(parents=True)
        if repo == C.REPO:
            (dest / 'sets').mkdir()
            shutil.copyfile(SOURCE / 'sets/l04.jsonl', dest / 'sets/l04.jsonl')

    def tracked(self, path, env):
        p = path / 'sets/l04.jsonl'
        return {'l04': C.sha(p.read_bytes())} if p.exists() else {'source': 'pinned-unchanged'}

    def private(self, args, env, **kwargs):
        args = [str(x) for x in args]
        if args[:2] == ['docker', 'exec']:
            return json.dumps({'profile': 'clean', 'active': [], 'extra': [],
                               'clock': {'as_of': '2026-09-15T10:00:00Z'}, 'prompt_sha256': 'unchanged'}).encode()
        if 'ps' in args:
            return b'isolated-test'
        raise AssertionError(args)

    def inspect(self, cid, env):
        return {'Id': 'isolated-test', 'HostConfig': {'PortBindings': {}}}, {
            'OPENROUTER_API_KEY': 'test-only-memory-key', 'LLM_MODEL': self.model}

    def run(self, args, cwd, env, log, allowed=(0,), **kwargs):
        args = [str(x) for x in args]
        Path(log).parent.mkdir(parents=True, exist_ok=True)
        if 'down' in args:
            self.down = True
        if 'up' in args:
            self.model = env.get('L14_STAND_MODEL', C.MODEL)
            self.stand_envs.append(dict(env))
        if '--entrypoint' not in args:
            Path(log).write_text('offline operation\n')
            return 0
        values = dict(args[i + 1].split('=', 1) for i, a in enumerate(args[:-1]) if a == '-e')
        name = args[args.index('--name') + 1]
        sample = re.search(r'-(b7-r\d\d|b7-fallback|b8|b9|b10)-(plan|eval)$', name).group(1).upper()
        if sample.startswith('B7-R'):
            sample = sample.replace('B7-R', 'B7-r')
        if sample == 'B7-FALLBACK':
            sample = 'B7-fallback'
        spec = {'id': sample, 'sets': values['SET'], 'cases': values['CASE'], 'defects': values['DEFECTS']}
        if sample == 'B10':
            spec['environment_error'] = True
        self.calls.append((sample, args, dict(env)))
        if '-c' in args:
            plan = {'case_ids': [spec['cases']], 'set_hash': 'hash-' + spec['cases'],
                'agent_calls': 1, 'judge_calls': 0,
                'unit_sources': {'manual': {'tests': 6}, 'generated': {'tests': 26}},
                'contracts': {'ORD-001': {'expected_tool_calls': ['get_account', 'check_limits']}}}
            Path(log).write_text('L14_PLAN_JSON=' + json.dumps(plan) + '\n')
            return 0
        self.serial += 1
        passed = self.controls[int(sample[-2:]) - 1] if sample.startswith('B7-r') else sample == self.green_at
        if sample == self.fail_at and not self.fail_after_raw:
            raise C.SafeError('Injected offline stop')
        reports = cwd / 'reports'
        reports.mkdir(exist_ok=True)
        (reports / ('run-offline-%02d.json' % self.serial)).write_text(json.dumps(report(spec, passed)))
        if sample != 'B10':
            path = reports / 'traces' / ('offline-%02d' % self.serial) / (spec['cases'] + '-run1-turn1.json')
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'case': spec['cases'], 'answer': 'FULL ANSWER ' * 60,
                                       'trace': {'tool_calls': ['get_account', 'check_limits']}}))
        Path(log).write_text('offline evaluator complete\n')
        if sample == self.fail_at:
            raise C.SafeError('Injected offline stop after raw report')
        return 0 if passed else 1


class HomeworkCollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.root = Path(self.tmp.name)
        self.old = list(C.SECRETS)
        C.SECRETS[:] = ['test-only-memory-key']

    def tearDown(self):
        C.SECRETS[:] = self.old
        self.tmp.cleanup()

    def workflow_fixture(self, fake, cleanup_error=False):
        folder = self.root / 'capture/20261202T210000Z-0123456789'
        (folder / 'evidence').mkdir(parents=True)
        state = {'schema': C.SCHEMA, 'invocations': {}, 'builds': {}}
        original = {'container_id': 'original', 'source': 'unchanged-original'}
        alignment = {'LLM_TEMPERATURE': '', 'LLM_REASONING': '', 'MAX_AGENT_STEPS': '12',
                     'SUMMARIZE_AFTER_STEPS': '8', 'CLOCK_OVERRIDE': '2026-09-15T10:00:00Z'}
        def cleanup(*args, **kwargs):
            if cleanup_error:
                raise subprocess.TimeoutExpired('offline rm', 30)
            return subprocess.CompletedProcess(args, 0)
        patches = [mock.patch.object(C, 'original_snapshot', return_value=('test-only-memory-key', alignment, original)),
            mock.patch.object(C, 'clone_pin', side_effect=fake.clone), mock.patch.object(C, 'tracked_hashes', side_effect=fake.tracked),
            mock.patch.object(C, 'private', side_effect=fake.private), mock.patch.object(C, 'inspect_container', side_effect=fake.inspect),
            mock.patch.object(C, 'run', side_effect=fake.run), mock.patch.object(C.subprocess, 'run', side_effect=cleanup)]
        return folder, state, patches

    def execute(self, fake, should_raise=False, cleanup_error=False):
        folder, state, patches = self.workflow_fixture(fake, cleanup_error)
        for p in patches:
            p.start()
        try:
            if should_raise:
                with self.assertRaises(C.SafeError):
                    C.workflow(folder, state, {})
            else:
                C.workflow(folder, state, {})
        finally:
            for p in reversed(patches):
                p.stop()
        return folder, state

    def test_fixed_five_keep_green_and_red_first_red_only_one_B7(self):
        fake = FakeRuntime()
        folder, state = self.execute(fake)
        self.assertEqual(state['status'], 'four_new_red_builds_collected_no_labels_no_healer')
        controls = list((folder / 'evidence/controls/ORD-001').glob('r*/report.json'))
        self.assertEqual(len(controls), 5)
        group = json.loads((folder / 'evidence/control-group.json').read_text())
        self.assertEqual(group['verdicts_in_chronological_order'], [True, False, True, True, False])
        self.assertEqual(group['first_red_sample'], 'B7-r02')
        self.assertTrue(group['mixed_verdicts_observed'])
        self.assertIsNone(group['human_label'])
        self.assertFalse(group['fallback_used'])
        self.assertEqual((folder / 'evidence/B7/report.json').read_bytes(),
                         (folder / 'evidence/controls/ORD-001/r02/report.json').read_bytes())
        self.assertEqual(len(state['builds']), 4)
        self.assertEqual(state['evaluator_intents_recorded'], 8)
        self.assertEqual(state['observed_completed_chat_calls'], 7)
        self.assertAlmostEqual(state['observed_cost_usd_reported'], 0.0077)
        self.assertEqual(state['unresolved_intents_not_assumed_free'], [])
        self.assertTrue(state['original_preserved'] and state['pinned_sources_preserved'] and state['B9_case_restored'])
        self.assertTrue(fake.down)
        for _, args, env in fake.calls:
            self.assertIn('TRACES=1', args)
            self.assertIn('REPEAT=1', args)
            self.assertIn('OPENROUTER_API_KEY=', args)
            self.assertNotIn('OPENROUTER_API_KEY', env)
        self.assertEqual([e['L14_STAND_MODEL'] for e in fake.stand_envs], [C.MODEL, C.INVALID_MODEL])
        self.assertTrue(all(e['OPENROUTER_API_KEY'] == 'test-only-memory-key' for e in fake.stand_envs))
        for p in (folder / 'evidence').rglob('*'):
            if p.is_file():
                self.assertNotIn(b'test-only-memory-key', p.read_bytes())
        self.assertGreater(len(json.loads(next((folder / 'evidence/B7/traces').rglob('*.json')).read_text())['answer']), 300)

    def test_all_green_uses_only_predeclared_fallback_budget_nine(self):
        fake = FakeRuntime(controls=(True,) * 5)
        folder, state = self.execute(fake)
        group = json.loads((folder / 'evidence/control-group.json').read_text())
        self.assertTrue(group['fallback_used'])
        self.assertFalse(group['mixed_verdicts_observed'])
        self.assertIsNone(group['human_label'])
        self.assertEqual(state['evaluator_intents_recorded'], 9)
        self.assertEqual(state['observed_completed_chat_calls'], 8)
        self.assertEqual(state['builds']['B7']['source_sample'], 'B7-fallback')
        self.assertIn('D26', json.loads((folder / 'evidence/B7/report.json').read_text())['profile'])

    def test_all_red_is_not_falsely_declared_flaky(self):
        fake = FakeRuntime(controls=(False,) * 5)
        folder, state = self.execute(fake)
        group = json.loads((folder / 'evidence/control-group.json').read_text())
        self.assertFalse(group['mixed_verdicts_observed'])
        self.assertFalse(group['fallback_used'])
        self.assertEqual(group['first_red_sample'], 'B7-r01')
        self.assertIsNone(group['human_label'])
        self.assertEqual(state['evaluator_intents_recorded'], 8)

    def test_unexpected_B9_green_restores_case_and_still_counts_paid_result(self):
        fake = FakeRuntime(green_at='B9')
        folder, state = self.execute(fake, should_raise=True, cleanup_error=True)
        self.assertTrue(state['B9_case_restored'] and state['pinned_sources_preserved'])
        self.assertNotIn('B10', state['invocations'])
        self.assertEqual(state['observed_completed_chat_calls'], 7)
        self.assertEqual(json.loads((folder / 'evidence/B9/report.json').read_text())['exit_code'], 0)
        self.assertTrue(state['container_cleanup_errors'])

    def test_interruption_after_raw_recovers_read_only_without_any_subprocess(self):
        fake = FakeRuntime(fail_at='B8', fail_after_raw=True)
        folder, state = self.execute(fake, should_raise=True)
        self.assertEqual(state['unresolved_intents_not_assumed_free'], ['B8'])
        self.assertFalse((folder / 'evidence/B8/report.json').exists())
        with mock.patch.object(C, 'run') as run, mock.patch.object(C, 'private') as private, \
             mock.patch.object(C.subprocess, 'run') as subprocess_run:
            C.recover_exports(folder, state)
        run.assert_not_called(); private.assert_not_called(); subprocess_run.assert_not_called()
        self.assertEqual(state['invocations']['B8']['status'], 'raw_recovered_export_only')
        self.assertEqual(state['observed_completed_chat_calls'], 6)
        self.assertEqual(state['unresolved_intents_not_assumed_free'], [])
        self.assertTrue((folder / 'evidence/B8/report.json').is_file())

    def test_ambiguous_intent_replay_exports_only_and_keeps_unknown_cost(self):
        home = self.root / 'home'
        folder = home / 'Downloads/l14-homework-red-build-capture/20261202T210000Z-0123456789'
        C.save(folder / 'evidence/state.json', {'schema': C.SCHEMA,
            'invocations': {'B7-r01': {'started_at': '2026-12-02T21:00:00Z'}}, 'builds': {}})
        C.save(folder.parent / 'latest.json', {'attempt': folder.name})
        folder.parent.chmod(0o700)
        with mock.patch.object(C.platform, 'system', return_value='Darwin'), \
             mock.patch.object(C.shutil, 'which', return_value='/existing'), \
             mock.patch.object(C.Path, 'home', return_value=home), \
             mock.patch.object(C, 'export_evidence') as export, mock.patch.object(C, 'workflow') as workflow:
            self.assertEqual(C.main([]), 0)
        workflow.assert_not_called(); export.assert_called_once()

    def test_ret108_only_expected_output_changes_and_wrong_reference_stops(self):
        raw = (SOURCE / 'sets/l04.jsonl').read_bytes()
        before = [json.loads(l) for l in raw.decode().splitlines() if l.strip()]
        expected = copy.deepcopy(before)
        next(r for r in expected if r['id'] == 'RET-108')['expected_output'] = '999'
        self.assertEqual([json.loads(l) for l in C.mutate_ret108(raw).decode().splitlines() if l.strip()], expected)
        row = next(r for r in before if r['id'] == 'RET-108')
        row['additional_metadata']['reference'] = 'different reference'
        with self.assertRaises(C.SafeError):
            C.mutate_ret108(json.dumps(row).encode())

    def test_control_condition_difference_rejects_flaky_claim(self):
        spec = {'id': 'r', 'sets': 'l03', 'cases': 'ORD-001', 'defects': ''}
        rows = [{'record': report(spec, n % 2 == 0), 'runtime': {'clock': 'same'}, 'sample_id': str(n)} for n in range(5)]
        rows[4]['record']['set_hash'] = 'different'
        with self.assertRaises(C.SafeError):
            C.select_control(rows)

    def test_report_and_plan_guards_reject_skips_judge_and_wrong_own_tool_contract(self):
        spec = dict(C.SCENARIOS[0])
        r = report(spec)
        r['skipped'] = 1
        with self.assertRaises(C.SafeError):
            C.validate_report(r, spec, {'set_hash': r['set_hash']}, 1)
        p = self.root / 'plan.log'
        spec = {'id': 'r', 'sets': 'l03', 'cases': 'ORD-001', 'defects': ''}
        p.write_text('L14_PLAN_JSON=' + json.dumps({'case_ids': ['ORD-001'], 'agent_calls': 1,
            'judge_calls': 0, 'contracts': {'ORD-001': {'expected_tool_calls': ['check_limits']}},
            'unit_sources': {'manual': {'tests': 6}, 'generated': {'tests': 26}}}))
        with self.assertRaises(C.SafeError):
            C.read_plan(p, spec)

    def test_capture_blocks_mutated_previous_report_and_unknown_key_prefix(self):
        repo, dest = self.root / 'repo', self.root / 'dest'
        (repo / 'reports').mkdir(parents=True); dest.mkdir()
        p = repo / 'reports/run-old.json'; p.write_text('{}'); before = C.inventory(repo)
        p.write_text('{"changed":true}')
        (repo / 'reports/run-new.json').write_text('{}')
        with self.assertRaises(C.SafeError):
            C.capture_new(repo, before, {}, dest)
        p.write_text('{}')
        (repo / 'reports/run-new.json').write_text('{"key":"sk-or-v1-private"}')
        with self.assertRaises(C.SafeError):
            C.capture_new(repo, before, {}, dest)
        self.assertFalse((dest / 'report.json').exists())

    def test_export_whitelist_excludes_runtime_and_marks_partial(self):
        folder = self.root / 'capture/20261202T210000Z-0123456789'
        (folder / 'evidence').mkdir(parents=True); (folder / 'runtime').mkdir()
        (folder / 'runtime/.env').write_text('excluded')
        state = {'schema': C.SCHEMA, 'status': 'stopped_no_automatic_retry',
                 'invocations': {'B7-r01': {'started_at': 'ambiguous'}}, 'builds': {}}
        with mock.patch.object(C.subprocess, 'run'):
            z = C.export_evidence(folder, state)
        with zipfile.ZipFile(z) as archive:
            self.assertEqual(sorted(archive.namelist()), ['export-summary.txt', 'state.json'])
            self.assertIn('stopped_no_automatic_retry', archive.read('export-summary.txt').decode())
        self.assertEqual(state['unresolved_intents_not_assumed_free'], ['B7-r01'])

    def test_real_entrypoint_preserves_success_and_bounds_error_output(self):
        source = COLLECTOR.read_text()
        for statement, code, expected, private in [
            ('return 0', 0, '', ''),
            ('raise SafeError("public bounded error")', 1, 'public bounded error', ''),
            ('raise RuntimeError("PRIVATE_EXCEPTION_DETAIL")', 1, 'службова помилка', 'PRIVATE_EXCEPTION_DETAIL'),
        ]:
            tree = ast.parse(source)
            main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'main')
            main.body = ast.parse('def stub():\n    ' + statement).body[0].body
            ast.fix_missing_locations(tree)
            stderr = io.StringIO()
            with mock.patch('sys.stderr', stderr), self.assertRaises(SystemExit) as stopped:
                exec(compile(tree, C.__file__, 'exec'), {'__name__': '__main__', '__file__': C.__file__})
            self.assertEqual(stopped.exception.code, code)
            if expected:
                self.assertIn(expected, stderr.getvalue())
            else:
                self.assertEqual(stderr.getvalue(), '')
            if private:
                self.assertNotIn(private, stderr.getvalue())

    def test_source_parses_as_python39_and_no_credential_written_in_generated_override(self):
        src = COLLECTOR.read_text()
        ast.parse(src, feature_version=(3, 9))
        fake = FakeRuntime(); folder, state = self.execute(fake)
        override = json.loads((folder / 'runtime/model-override.json').read_text())
        self.assertEqual(override['services']['stand']['environment']['LLM_MODEL'],
                         '${L14_STAND_MODEL:-' + C.MODEL + '}')
        self.assertNotIn('test-only-memory-key', json.dumps(override))


if __name__ == '__main__':
    unittest.main()
