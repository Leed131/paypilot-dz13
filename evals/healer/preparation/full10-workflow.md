# Full10 measurement workflow

This workflow is a manual, read-only measurement intent in `Leed131/paypilot-dz13`. It does not publish comments, apply proposals, push files, or change the prior assignment repository.

The full human label and raw-report seal is `c5f05ecffe81eb8c8b09f8f99db742672de0870a`. The workflow expects the real committed cohort specification at `evals/healer/cohorts/full10-20261202-01.json`; the specification must reference that seal and preserve the original six-build origin seal. Guard, baseline and scorer code come from reviewed commit `e1783e997f7712d44f02bf30b560907a8381be41`.

Before receiving the provider key, the job confirms the current run is the only run in this unique workflow's history. `run_attempt == 1` also rejects Actions reruns. A fixed concurrency group prevents simultaneous dispatches from entering the paid step. Missing or ambiguous history fails closed. A new measurement after a stopped attempt requires a separately reviewed intent and workflow; this workflow must not be rerun to obtain a preferred result.

The unchanged baseline makes 20 logical requests for ten builds: one triage and one heal per build. Its existing retry policy permits at most 80 provider HTTP attempts. The 100-minute timeout covers the theoretical retry ceiling and artifact export; cancellation or infrastructure loss can still interrupt export. Actual attempts, response usage and reported cost are recorded separately in `provider-attempts.json`; the planned bound is not a claim that 80 calls occurred.

The model receives the guard's sealed label-free bundle. Ground truth is joined for scoring only after all generation is complete. Both completed and partial input/output evidence are preserved in an artifact after a bounded credential/symlink scan. Artifact upload is blocked if the scan fails. No agent proposal is applied.

Local validation only: `python3 test_workflow.py` runs 13 regressions for dispatch scope, read-only tokens, duplicate/ambiguous intent rejection, source mismatch, inline Python syntax, partial evidence preservation, credentials and symlinks. No provider or GitHub request is made by these tests.
