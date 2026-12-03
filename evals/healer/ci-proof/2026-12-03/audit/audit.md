# Аудит нових CI-доказів dz13

Аудит виконано offline на завантажених артефактах; зовнішніх або модельних звернень не було.

| Доказ | D19 PR #1 | B4 PR #2 |
| --- | --- | --- |
| Run | [47174215872](https://github.com/Leed131/paypilot-dz13/actions/runs/47174215872) | [47174228086](https://github.com/Leed131/paypilot-dz13/actions/runs/47174228086) |
| Head | `f947bf656dc7c131c24f3e45465eb5944c5b29af` | `8b91e0182b3669f1d5d8dc46c47d46ce36779a5f` |
| Результат | 31/37, 6 failed, exit 1 | 37/37, exit 0 |
| Час контуру | 134,8 с | 140,9 с |
| `profile` | `clean+D19` | `clean` |
| Незмінні поля | `base.v1`, `bef6e937ed2d`, `not-used`, `rubric.v1` | Ті самі |
| SHA traces | 37/37 перевірено | 37/37 перевірено |
| L11 unit-тести | 6 manual + 26 generated passed | 6 manual + 26 generated passed |
| Вартість із usage у записаних LLM-spans | $0,01529078 | $0,01611599 |

У кожному JSON є всі шість полів. Обидва `trace-manifest.json` перевірено за складом, розмірами та SHA кожного з 74 файлів. Trace LLM-spans не є окремим лічильником HTTP-спроб; вартість вище — сума записаного `provider.cost_usd` без повторного виклику.

## Власний червоний кейс

Повний tool span `DIS-006` у D19 run містить `eligible=True`, `window_days=90`, `tx_date=2026-07-14`, `as_of=2026-09-15`. Минуло 63 дні при чинному вікні 60; правильний результат — `False`. Це інструментальний доказ справжнього дефекту, а не лише regex по відповіді.

Додаткові червоні — `DIS-001`, `DIS-002`, `DIS-002-N`, `DIS-003`, `ORD-001`. У `ORD-001` зайвий `quote_fx`; не слід приписувати всі шість червоних одній доведеній причині.

## Правка B4 через той самий гейт

У зеленому full daily `LIM-003` повертає з `check_limits` місячний залишок **964666 EUR**, добовий — **95086 EUR**. Повний прогін має `PROFILE=clean`. Окремі п'ять offline перевірок у PR охоплюють D22=true, clamp, неокруглений FX до фінального округлення, clean і невідомого клієнта; повний clean-прогін не видається за full-D22 прогін.

## Живий triage помилився

[Коментар бота](https://github.com/Leed131/paypilot-dz13/pull/1#issuecomment-7388292333) вибрав перший червоний `DIS-001` і назвав проблему `stale_case / fix_case`. Для навмисно ввімкненого D19 правильна причина — `real_defect / fix_system`: агент не повинен підганяти очікування під дефектне вікно 90 днів.

Це **новий промах живого CI review**, окремий від full10 calibration з 10/10 узгодженості. Запропонована поверхня включає `evals/sets/l03`; `needs_human=True`, `blocked_by_boundary=True`. Правки не застосовано. Текст пропозиції не є дозволом змінювати набір.

Живий review зробив 2 HTTP 200, звітна сума **$0,0006796**. Setup excerpt підтверджує compute-токен **Contents: read**, **Metadata: read**, без права на запис коду. Окремий publisher залишив коментар; його право PR-write не належить compute.

Налаштування branch protection, поточний merge block і закриття PR цим offline аудитом не перевірялися — root фіксує їх окремо після фактичної дії.

Машинні деталі, точні report/trace SHA й tool results: [audit.json](audit.json).
