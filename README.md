# CI-агент і Self-Healing Policy · L14 / ДЗ_13

Окреме публічне ДЗ на власному гейті. Людські мітки B1–B10 закомічено до відповідних пропозицій; попередні репозиторії й історичний вимір N=6 збережено.

- [Heal report: дані, 10 пропозицій, метрики, промахи, CI й декларація AI](evals/healer/heal_report.md).
- [Self-Healing Policy: 10 рядків, Read / Compute → підтверджений Write → ніколи](docs/self-healing-policy.md).
- [Розмітка B1–B10](evals/healer/red_builds.jsonl) і [специфікація повного виміру](evals/healer/cohorts/full10-20261202-01.json).
- [Сирі виходи full10, вхідний bundle і незалежний аудит](evals/healer/measurements/full10-20261202-01/).
- [D19 PR #1: червоний daily та коментар triage](https://github.com/Leed131/paypilot-dz13/pull/1).
- [B4 PR #2: видалення D22 overwrite, зелений daily, без автоматичного мерджу](https://github.com/Leed131/paypilot-dz13/pull/2).
- [Рядок 7 Launch Readiness Assessment](docs/launch-readiness-assessment.md) і [Generation Review Log](docs/l14-generation-review-log.md).

Вимір 2026-12-03: triage **10/10 = 100% [72%; 100%]**, первинний FHR **0/10 = 0% [0%; 28%]**, автономний FHR **2/6 = 33% [10%; 70%]**. Інтервали Вілсона 95%. Це оцінка пропозицій, не застосованих патчів. Автоматичного Write немає.

Поточні десять пропозицій — у каталозі `evals/healer/measurements/full10-20261202-01/raw/_l14-full10-output/proposals/`. Кореневий `evals/healer/proposals/` містить незмінні історичні шість; їх не підмінено новими виходами.
