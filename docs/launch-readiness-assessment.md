# Launch Readiness Assessment — рядок 7

Цей витяг підготовлено асистентом із фактичного виміру та Self-Healing Policy; він не підміняє інші рядки фінального проєкту.

| Рядок | Питання | Рішення та доказ |
| --- | --- | --- |
| 7 | Де AI у нашому процесі й де його межі? | Мандат Ship it. Автономно — Read / Compute: прочитати дозволений звіт, сформувати гіпотезу й пропозицію, опублікувати bounded comment через окремий publisher. Зворотний Write — після людського review конкретного diff в окремому PR через той самий daily. Ніколи — кейси, очікування, assertions, scorer, specs, незалежні оракули, ADR, політики, gate, людські мітки, credentials, merge або release. N=10: triage 10/10 [72%;100%], первинний FHR 0/10 [0%;28%], автономний FHR 2/6 [10%;70%]. Верхня межа 70% не обґрунтовує автономний Write. |

Джерела: [рядки 3–7 Self-Healing Policy](self-healing-policy.md), [heal report](../evals/healer/heal_report.md), [фактичний full10 run](https://github.com/Leed131/paypilot-dz13/actions/runs/47173623723), [зелений B4 PR #2](https://github.com/Leed131/paypilot-dz13/pull/2). У повному червоному CI run triage помилився зі stale_case; рекомендація до protected sets лишилася заблокованою. Це додаткова підстава зберігати межу.
