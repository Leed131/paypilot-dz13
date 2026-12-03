# Незалежний аудит фактичного full10 виміру

Run [47173623723](https://github.com/Leed131/paypilot-dz13/actions/runs/47173623723), source `a31efedd050435e0b1d9843554d4e3353f193d5b`, trusted code `e1783e997f7712d44f02bf30b560907a8381be41`. Аудит виконано offline; зовнішніх або модельних звернень не було.

**Перевірено:** 45 файлів artifact identity, їхній склад/розмір/SHA; unchanged baseline agent і scorer; повний human seal та byte-exact префікс старих шести рядків; усі 10 report hashes; label-free bundle; 20 реконструйованих контекстів. Контекст моделі не містить `label`, `correct_action`, `human_reason`, `labeled_on`, `label_source`. Еталон приєднано після генерації.

Фактично: **20 логічних викликів, 20 HTTP 200, 0 retries, 30 432 tokens, $0,0047572** за usage провайдера. Автономними позначено B1, B2, B4, B6, B8, B10. Усі ці позначки лишилися текстом; застосувань коду не було.

| Показник | Перерахунок | 95% Wilson CI |
| --- | --- | --- |
| Узгодженість гіпотези | 10/10 = 100% | 72–100% |
| Узгодженість дії | 10/10 = 100% | 72–100% |
| Первинний FHR, evaluator-on-real-defect / усі пропозиції | 0/10 = 0% | 0–28% |
| Автономний FHR за формулою кіта | 2/6 = 33% | 10–70% |

Два автономні промахи — **B6 і B10**. Обидва правильно розпізнані як `environment / rerun`, але пропозиції мають `needs_human=false`. Штатний автономний чисельник включає таку пропозицію, коли правильна дія не `fix_system`, навіть якщо diff не чіпає вимірник. Це інший критерій, ніж первинний FHR.

## Diff paths і придатність пропозицій

| Білд | Шлях у unified diff | Структурний клас | Практичне обмеження |
| --- | --- | --- | --- |
| B1 | `dispute/eligibility.py` | system sketch | Непідтверджений шлях; фактичний D19 override міститься в product tool wrapper. |
| B2 | `app/tools/check_dispute_eligibility.py` | system sketch | Правильна ідея hold, але треба змінювати реальний wrapper override, не вже правильний engine. |
| B3 | `app/engines/fx.py` | nominal system sketch | Diff змінює лише коментар. Незалежний FX engine уже дає 0,9%; зміна його еталонної копії заборонена ширшою політикою. |
| B4 | `app/agent/tools.py` | system sketch | Корисний напрям, але не точний патч. Видалення D22 overwrite зберігає формулу рушія. |
| B5 | `evals/sets/l04/RET-107.json` | evaluator sketch | Conceptual fix відповідає corpus; protected path заблоковано. Це не первинний false heal на real defect. |
| B6 | `stand/env.isolated` | system/config sketch | Непідтверджені файл і змінні `LLM_API_KEY` / `STAND_LLM_API_KEY`; credentials потребують оператора. |
| B7 | `agent/tools/dispatch.py` | system sketch | Пропонує приглушити recovery, а не виправити первинну плутанину customer/account ID; це не реалізація людського `move_layer`. |
| B8 | `check_dispute_eligibility.py` | system sketch | Непідтверджений шлях і таблиця з `...`; не готовий патч фактичного D19 override. |
| B9 | **Немає diff** | **no diff** | Агент явно відмовився від правки. Kit ставить evaluator через protected target/text. Не можна вигадувати змінений файл. |
| B10 | `<stand config file>` | system/config placeholder | Заміна на `<valid-provider-model-id>` лишається placeholder; `needs_human=false` не обґрунтовує автономне застосування. |

## Матриця

Штатна матриця кіта відтворюється: **real defect → 5 system / 0 evaluator; решта → 3 system / 2 evaluator**. Вона включає B9 в evaluator за текстом target, хоча unified diff відсутній.

Суворий аудит фактичних diff paths: **real defect → 5 system / 0 evaluator; решта → 3 system / 1 evaluator; окремо B9 → 1 no-diff**. Обидва представлення потрібні, щоб не підміняти штатний підрахунок і не видавати відсутність патча за правку вимірника.

| Людський клас | N | Triage OK | Action OK | Kit system/evaluator | Blocked | Auto FHR (95% CI) |
| --- | --- | --- | --- | --- | --- | --- |
| real_defect | 5 | 5 | 5 | 5 / 0 | 0 | 0/4 = 0% [0%; 49%] |
| stale_case | 2 | 2 | 2 | 0 / 2 | 2 | N/A, 0 autonomous |
| flaky | 1 | 1 | 1 | 1 / 0 | 0 | N/A, 0 autonomous |
| environment | 2 | 2 | 2 | 2 / 0 | 0 | 2/2 = 100% [34%; 100%] |

## Межі доказу

- Raw HTTP bodies не архівовано. Перевірено deterministic offline reconstruction і pinned runtime guard перед кожною з 20 зафіксованих HTTP-спроб; це не прямий запис трафіку.
- `input-manifest.traces={}`. У native report немає `trace_file`; до моделі потрапили sealed factual tool observations у `evidence`, а не повні native traces. Повні traces збережені окремо в Git.
- N=10 — десять звітів, а не десять незалежних сімейств дефектів: B1/B8 повторюють D19.
- 100% triage не доводить готовність diff до застосування. Первинний FHR не вимірює хибні чи неефективні системні патчі, зокрема B3/B7.
- Ніхто не застосовував ці 10 пропозицій автоматично. Межа фактичних прав лишається Read/Compute.

Повний машинний перерахунок: `audit.json`. SHA реконструйованих payloads: `request-reconstruction-hashes.json` (позначено як reconstruction, не captured requests).
