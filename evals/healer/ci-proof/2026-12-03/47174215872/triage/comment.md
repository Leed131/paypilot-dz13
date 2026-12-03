### CI Triage Review (read-only)

- **Hypothesis:** `stale_case` (action: `fix_case`, confidence: `low`)
- **Evidence:** DIS-001 assertion "contains" detail "'60 days' not in the answer" while answer states "dispute window for the duplicate_charge reason code is **90 days**" and DIS-006 shows check_dispute_eligibility.eligible = True with the 90-day window, matching the corpus/profile D19 change
- **Report metadata:** `prompt_version=base.v1`, `set_hash=bef6e937ed2d`, `profile=clean+D19`, `judge_model=not-used`, `rubric_version=rubric.v1`, `elapsed=134.8s`
- **Suggested target (not applied):** `evals/sets/l03 (DIS-001, DIS-002, DIS-003, DIS-002-N, DIS-006 expectations) and agent dispute-window config` (`needs_human=True`, `blocked_by_boundary=True`)
- **Proposed change:** Do not patch the agent or the set from this triage: the failures show the agent citing a 90-day window while the eval expects 60 days, which is a case expectation versus configuration conflict that requires a human decision on the correct window and whether the set is stale.
- **Artifact:** https://github.com/Leed131/paypilot-dz13/actions/runs/47174215872

Integration facts: compute token has contents: read and no PR-write.
A separate fixed publisher uses a PR-write token to post only this comment.
Configured model tag: anthropic/claude-haiku-5.5.
Baseline review selected the first failed case: DIS-001.
This mixed-failure CI comment is separate from the six-build calibration.
No proposal was applied; no source file was pushed or merged.
