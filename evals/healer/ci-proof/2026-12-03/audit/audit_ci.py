"""Read-only actual CI artifact validation. Does not call providers or GitHub."""
from pathlib import Path
import hashlib
import json
from decimal import Decimal

BASE=Path(__file__).resolve().parents[1]
ROOT=BASE/'ci-results'
OUT=Path(__file__).resolve().parent
VERSION=('prompt_version','set_hash','profile','judge_model','rubric_version','elapsed')

def sha(raw): return hashlib.sha256(raw).hexdigest()
def walk(value):
    if isinstance(value,dict):
        if 'name' in value and 'attributes' in value:
            yield value
        for item in value.values(): yield from walk(item)
    elif isinstance(value,list):
        for item in value: yield from walk(item)

def validate(run, expected):
    root=ROOT/str(run)/'eval-report/extracted'
    report_raw=(root/'report.json').read_bytes();report=json.loads(report_raw)
    assert all(f in report for f in VERSION)
    assert report['set_hash']=='bef6e937ed2d' and report['prompt_version']=='base.v1'
    assert report['judge_model']=='not-used' and report['gate']=='daily'
    for key,value in expected.items(): assert report[key]==value,(key,report[key],value)
    manifest=json.loads((root/'trace-manifest.json').read_bytes())
    assert manifest['source_present'] and manifest['file_count']==37==len(manifest['files'])
    listed=set();all_spans=[];model_tags=set()
    for entry in manifest['files']:
        rel=Path(entry['path']);assert not rel.is_absolute() and '..' not in rel.parts
        p=root/'traces'/rel;raw=p.read_bytes()
        assert len(raw)==entry['bytes'] and sha(raw)==entry['sha256']
        assert b'sk-or-v1-' not in raw
        listed.add(rel.as_posix());trace=json.loads(raw)
        all_spans.extend(walk(trace['trace']))
        model_tags.add(trace['trace']['attributes']['run.model'])
    assert listed=={str(p.relative_to(root/'traces')) for p in (root/'traces').rglob('*') if p.is_file()}
    llm=[s for s in all_spans if s['name']=='llm.call']
    assert len({s['span_id'] for s in llm})==len(llm)
    total_cost=sum((Decimal(str(s['attributes'].get('provider.cost_usd',0))) for s in llm),Decimal(0))
    result={'run_id':run,'report_sha256':sha(report_raw),'version_fields':{f:report[f] for f in VERSION},
      'passed':report['passed'],'failed':report['failed'],'total':report['total'],'exit_code':report['exit_code'],
      'failed_cases':[{'id':c['id'],'detail':c['detail']} for c in report['cases'] if not c['passed']],
      'trace_manifest_sha256':sha((root/'trace-manifest.json').read_bytes()),'trace_files_verified':len(listed),
      'l11_unit_tests':report['unit_tests'],'completed_llm_spans':len(llm),
      'provider_reported_trace_cost_usd':str(total_cost),'trace_model_tags':sorted(model_tags)}
    return result,report,all_spans

red,rr,rs=validate(47174215872,{'passed':31,'failed':6,'total':37,'exit_code':1,'profile':'clean+D19'})
green,gr,gs=validate(47174228086,{'passed':37,'failed':0,'total':37,'exit_code':0,'profile':'clean'})
red['head_sha']='f947bf656dc7c131c24f3e45465eb5944c5b29af'
green['head_sha']='8b91e0182b3669f1d5d8dc46c47d46ce36779a5f'
# Pull exact tool results from the selected traces, not from answer wording.
def selected_tool(run,case,tool):
    root=ROOT/str(run)/'eval-report/extracted'
    p=next((root/'traces').rglob(case+'-run1-turn1.json'))
    trace=json.loads(p.read_bytes())
    spans=[s for s in walk(trace['trace']) if s['name']=='tool.'+tool]
    assert len(spans)==1
    return {'path':str(p.relative_to(ROOT/str(run))),'sha256':sha(p.read_bytes()),
        'arguments':spans[0]['attributes']['tool.arguments'],'result':spans[0]['attributes']['tool.result']}
red['DIS-006_tool']=selected_tool(47174215872,'DIS-006','check_dispute_eligibility')
assert red['DIS-006_tool']['result']['eligible'] is True
assert red['DIS-006_tool']['result']['window_days']==90
red['DIS-006_tool']['correct_expectation']={'eligible':False,'window_days':60,'transaction_age_days':63}
green['LIM-003_tool']=selected_tool(47174228086,'LIM-003','check_limits')
assert green['LIM-003_tool']['result']['monthly_remaining_eur']==964666.0
assert green['LIM-003_tool']['result']['daily_remaining_eur']==95086.0
review=ROOT/'47174215872/l14-triage-evidence/extracted'
comment=(review/'comment.md').read_text();review_input=json.loads((review/'review-input.json').read_bytes())
assert review_input['first_failed_case']=='DIS-001'
assert review_input['report_sha256']==red['report_sha256']
assert '**Hypothesis:** `stale_case` (action: `fix_case`' in comment
assert '`needs_human=True`, `blocked_by_boundary=True`' in comment
attempts=json.loads((review/'provider-attempts.json').read_bytes())
assert len(attempts)==2 and all(a['http_status']==200 for a in attempts)
permissions=(ROOT/'triage-compute-token-permissions.log').read_text()
assert 'Contents: read' in permissions and 'Contents: write' not in permissions
assert 'PullRequests: write' not in permissions
summary={'schema':'l14-own-newrepo-ci-audit-v1','status':'passed_with_explicit_triage_error',
 'repository':'Leed131/paypilot-dz13','red':red,'green':green,
 'same_dataset_hash':red['version_fields']['set_hash']==green['version_fields']['set_hash'],
 'compute_permissions_excerpt':permissions.strip().splitlines(),
 'red_live_triage':{'first_failed_case':'DIS-001','hypothesis':'stale_case','action':'fix_case',
   'correct_D19_hypothesis':'real_defect','correct_D19_action':'fix_system',
   'needs_human':True,'blocked_by_boundary':True,'is_correct':False,
   'provider_http_attempts':len(attempts),'provider_reported_cost_usd':str(sum((Decimal(str(a['usage']['cost'])) for a in attempts),Decimal(0))),
   'proposal_applied':False,'distinct_from_full10_calibration':True,
   'comment_sha256':sha(comment.encode()),'review_input':review_input},
 'B4_regression_scope':'Five offline B4 checks in the PR explicitly set D22 true where applicable; full 37-case CI uses clean profile. Do not describe the clean full run as a D22 full run.',
 'limits':['Branch protection and PR closure not audited here; root must verify separately.',
 'Trace llm.call spans and cost are recorded spans, not separately instrumented HTTP-attempt counts.',
 'Six red cases do not all establish six independent D19 failures: ORD-001 has extra quote_fx.']}
(OUT/'audit.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'status':summary['status'],'red':red['passed'],'green':green['passed'],
 'traces_verified':red['trace_files_verified']+green['trace_files_verified'],
 'red_trace_cost':red['provider_reported_trace_cost_usd'],'green_trace_cost':green['provider_reported_trace_cost_usd'],
 'red_live_triage_correct':False},ensure_ascii=False))
