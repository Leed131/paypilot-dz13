# Нові CI-докази L14

- [D19 PR #1](https://github.com/Leed131/paypilot-dz13/pull/1): [run 47174215872](https://github.com/Leed131/paypilot-dz13/actions/runs/47174215872), 31/37, exit1; власний DIS-006 упав. Коментар бота помилково пропонує stale_case/fix_case; protected targets не застосовано.
- [B4 PR #2](https://github.com/Leed131/paypilot-dz13/pull/2): [run 47174228086](https://github.com/Leed131/paypilot-dz13/actions/runs/47174228086), 37/37, exit0; п’ять B4 checks входять до 119 offline tests. Повний daily — clean, D22=true охоплений offline probes.
- [Незалежний аудит обох артефактів](audit/audit.md), [compute token permissions](triage-compute-token-permissions.log), [коментар бота](red-pr-bot-comments.json).

У Git збережено сирі звіти, manifests, receipts, focused log excerpts і повні traces для DIS-001/DIS-006/LIM-003/ORD-001. Повні 74 traces перевірено в оригінальних eval-report артефактах; вони доступні за run links, не всі дублюються в цьому каталозі. Branch Protection — зовнішнє налаштування; запис фактичного блокування і стан закриття див. в описі PR #1 та Settings → Branches. Мерджів не виконано.
