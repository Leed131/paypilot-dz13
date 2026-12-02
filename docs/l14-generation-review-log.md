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

Reviewer цих обгорток — Codex. Після виправлення trace sealing пройшли 31/31 offline tests з `GITHUB_REPOSITORY=Leed131/paypilot-dz13`. Тест literal PR_BODY вже очищує зовнішнє оточення (`clear=True`), тому перевірку належності run URL не послаблювали. Це не запис людського схвалення коду: учасниці не приписуються написання або технічне review обгорток. Її фактичний внесок — власні мітки та окремо записане review B4; нові B7–B10 іще не розмічені. Хвилини людського review цих обгорток не вимірювалися.

## Підготовка запуску на Mac і нового CI

| Запис | Код асистента | Що перевірено |
| --- | --- | --- |
| GR-06 | Publisher нового репозиторію | Фіксований target `Leed131/paypilot-dz13`; дані моделі — inert text; жодного запису коду токеном compute |
| GR-07 | Перенесення наявного ключа в Secret нового репозиторію | Точний repo ID/public/admin і gh login; ключ лише RAM → stdin; помилки без приватного виводу; початковий контейнер незмінний — 7 mock tests |
| GR-08 | Збір B7–B10 | П’ять фіксованих повторів і всі їхні результати; fallback наперед заданий; немає вигаданого flaky; B9 відновлюється; після intent лише recovery/export — 13 mock tests |
| GR-09 | Самодостатній файл запуску | Явний прапорець Secret, правильний порядок фаз, зупинка після помилки, CLI --help exit 0, перевірка SHA вбудованих кодів і Python 3.9 — 7 tests |
| GR-10 | Повні CI-трейси | Збереження точних байтів/SHA, red report не переписується; секрет або symlink блокують upload; відсутність trace не видається за звіт — 5 tests |

У зібраній структурі нового репозиторію з `GITHUB_REPOSITORY=Leed131/paypilot-dz13` пройшли **63/63 stdlib offline tests** за 3,440 с. Це включає 31 перевірку measurement/CI й 32 перевірки helper/trace. Реальних Docker, GitHub, OpenRouter або модельних викликів під час тестів не виконано. Незалежний review виявив і допоміг виправити trace-sealing та перехоплення успішного SystemExit; це запис технічного review асистентів. Нові людські мітки B7–B10 ще не отримані й не підміняються результатами цих тестів.
