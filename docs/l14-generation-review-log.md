# Generation Review Log — обгортки повного виміру L14

Штатний агент кіта імпортовано byte-for-byte, а не згенеровано асистентом. SHA-256 агента: `88bebf0c92389d42dd564a9285964daf367895d8c2f94460375afbc1ad5c8fa3`; штатного scorer: `2852f2d234da96665b91ecdd3c7f4e99bac14fb6df81d530cf1bbf0d4dc6b9c5`.

| Запис | Що написав/адаптував асистент | Критерій технічного review | Фактична перевірка |
| --- | --- | --- | --- |
| GR-01 | Full-cohort validator | Нові мітки до пропозицій; початкові шість не переписані; видалення proposal не приховує порушення | Incremental history, змінений старий рядок, early/deleted proposal й output fixtures |
| GR-02 | Guard adapter | Точний committed spec і seals, label-free context, стабільний порядок, жодних label-файлів у bundle | Два ідентичні bundle; recursive sentinel stripping; ≥10 cardinality |
| GR-03 | Compute adapter | Lab-six лишається CI-review; calibration вимагає ≥10; actual HTTP окремо від logical calls | Fake coordinator: 20 логічних calls на 10 fixture rows; lab-six calibration rejected; provider не викликався |
| GR-04 | CI context adapter | `PR_BODY` — дані; run URL належить поточному `GITHUB_REPOSITORY`; finite own-repo allowlist | Literal multiline context і wrong-repository rejection до агента |
| GR-05 | Score adapter | Людський еталон приєднується після генерації; N динамічний; raw kit output збережений | Join десяти fixture outputs; autonomy 0/0 відображається N/A; старі lab-six тести проходять |
| GR-06 | Trace sealing після незалежного технічного review | Незмінність tool_calls між первинним seal, full seal і фактичним model bundle | Змінений source trace, повторний seal, змінений bundle trace, trace symlink і same-byte agent symlink відхилено до агента; незмінений trace пройшов |

Reviewer цих обгорток — Codex. Після виправлення trace sealing пройшли 31/31 offline tests з `GITHUB_REPOSITORY=Leed131/paypilot-dz13`. Тест literal PR_BODY вже очищує зовнішнє оточення (`clear=True`), тому перевірку належності run URL не послаблювали. Це не запис людського схвалення коду: учасниці не приписуються написання або технічне review обгорток. Її фактичний внесок — власні мітки та окремо записане review B4; нові B7–B10 пізніше розмічені учасницею й закріплені окремим seal c5f05ecffe81eb8c8b09f8f99db742672de0870a. Хвилини людського review цих обгорток не вимірювалися.

## Підготовка запуску на Mac і нового CI

| Запис | Код асистента | Що перевірено |
| --- | --- | --- |
| GR-06 | Publisher нового репозиторію | Фіксований target `Leed131/paypilot-dz13`; дані моделі — inert text; жодного запису коду токеном compute |
| GR-07 | Перенесення наявного ключа в Secret нового репозиторію | Точний repo ID/public/admin і gh login; ключ лише RAM → stdin; помилки без приватного виводу; початковий контейнер незмінний — 7 mock tests |
| GR-08 | Збір B7–B10 | П’ять фіксованих повторів і всі їхні результати; fallback наперед заданий; немає вигаданого flaky; B9 відновлюється; після intent лише recovery/export — 13 mock tests |
| GR-09 | Самодостатній файл запуску | Явний прапорець Secret, правильний порядок фаз, зупинка після помилки, CLI --help exit 0, перевірка SHA вбудованих кодів і Python 3.9 — 7 tests |
| GR-10 | Повні CI-трейси | Збереження точних байтів/SHA, red report не переписується; секрет або symlink блокують upload; відсутність trace не видається за звіт — 5 tests |

У зібраній структурі нового репозиторію з `GITHUB_REPOSITORY=Leed131/paypilot-dz13` пройшли **63/63 stdlib offline tests** за 3,440 с. Це включає 31 перевірку measurement/CI й 32 перевірки helper/trace. Реальних Docker, GitHub, OpenRouter або модельних викликів під час тестів не виконано. Незалежний review виявив і допоміг виправити trace-sealing та перехоплення успішного SystemExit; це запис технічного review асистентів. На момент цих тестів нові людські мітки B7–B10 ще не отримані; пізніші рішення збережені окремо й не підміняються результатами тестів.

## Фактичний нативний збір і людські рішення (2026-12-02)

Збір `20261202T213424Z-9038f060b8`: 8 evaluator intent, 7 завершених chat-звернень, сума округлених звітів $0,0035; provider HTTP count не вимірювався. Усі п’ять ORD-001 controls збережено, результати F/T/T/F/T; B7 — байтова копія першого червоного control, а не додатковий прогін. Початковий стенд збережено.

Асистент надав факти зі звітів, tool spans і повторного рушія; учасниця явно обрала B7 flaky/move_layer, B8 real_defect/fix_system, B9 stale_case/fix_case, B10 environment/rerun. Повні відповіді — у `evals/healer/human-reviews/full10/`. Це не blind review. У B7 окремо збережено уточнення асистента: нестабільність відтворення не виключає реальної помилки аргументу. Початкові шість людських рядків лишилися byte-for-byte; нові чотири закомічені до нового healer-прогону. Хвилини людського review не вимірювалися й не вигадуються.

| Код асистента | Що виявлено та виправлено | Перевірка |
| --- | --- | --- |
| ASCII delivery | Mac відхилив завантажений UTF-8-файл; додано strict ASCII версію з незмінними embedded source SHA | 9 targeted offline checks; нативний SHA download пройшов |
| Secret-only cached CLI | gh не був у PATH; використано наявний офіційний кеш із перевіркою ZIP/executable, без повторного collector | 18 offline tests; абсолютний Docker path обрано до зміни дочірнього PATH; незалежний review |
| Full10 manual workflow | Окремий вимір на seal; одна оплачувана спроба; фіксований source pin; еталон приховано від моделі; partial output зберігається | 13 offline tests і незалежний review; це ще не результат живого виміру |

Під час цих offline checks провайдер не викликався. Штатний агент та scorer не змінені. Новий вимір не переписує історичний N=6, а матиме окремий каталог `evals/healer/measurements/full10-20261202-01/`. У наборі повторюється сімейство D19: B1 і B8 — різні реальні звіти, не незалежні сімейства дефектів.

## Живі докази 2026-12-03

Учасниця вручну створила OpenRouter API key та зберегла його як GitHub Actions Secret `OPENROUTER_API_KEY` лише нового репозиторію. Значення ключа в чат, Git або матеріали виміру не передавалося. Cached-secret helper залишився перевіреним offline варіантом, але його успішного нативного виконання не заявляємо.

Full10 run [47173623723](https://github.com/Leed131/paypilot-dz13/actions/runs/47173623723) виконав незмінений baseline: 20 logical / 20 HTTP 200, без retries, 30432 tokens, $0,0047572. Аудит перевірив manifest, source SHA, відсутність людських полів у model bundle, request guard та реконструкцію 20 контекстів. Це не захоплення повних HTTP bodies; до моделі потрапили sealed factual evidence, а не повні native traces. Результати й обмеження — у heal report та окремому audit.

Новий PR #1: червоний daily 31/37, реальна помилка DIS-006, read-only compute та коментар бота. Бот неправильно назвав змішані падіння stale_case й запропонував protected targets; зміни не застосовано. Новий PR #2: та сама дворядкова правка за конкретним зауваженням учасниці, 119 offline tests і 37/37 daily. П’ять B4 checks охоплюють D22; повний CI працював із PROFILE=clean. Жодного повтору до зеленого чи послаблення assertions не було.

Автор технічної адаптації, wrapper/workflow коду, аудитів і тексту звіту — Codex. Учасниці належать зафіксовані мітки та конкретне review B4; технічне review всіх обгорток або хвилини такого review їй не приписуються.
