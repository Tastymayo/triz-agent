# База знаний ТРИЗ

Каталог содержит нормализованные данные, которые импортируются в таблицы
`triz_terms` (глоссарий) и `solution_cases` (разобранные кейсы). Данные
собраны из открытых источников с лицензией MIT и переведены/дополнены
внутри проекта.

## Состав

| Файл | Записей | Что внутри |
| --- | ---: | --- |
| `glossary/core_terms.json` | 67 | Базовые понятия ТРИЗ: противоречия, ИКР, веполь, ресурсы, методы |
| `glossary/principles_40.json` | 40 | 40 приёмов устранения технических противоречий |
| `glossary/parameters_39.json` | 39 | 39 параметров из таблицы противоречий |
| `glossary/standards_67.json` | 67 | Стандарты решения изобретательских задач (классы 1–5) |
| `glossary/effects.json` | 949 | Физические, химические и биологические эффекты |
| `cases/contradiction_matrix.json` | 1190 | Заполненные ячейки таблицы противоречий |
| `cases/standards_67.json` | 67 | Кейсы «проблема → стандартное решение» |
| `cases/effects_reviewed.json` | 54 | Проверенные кейсы применения эффектов |

Итого: **1162 термина** и **1311 кейсов** — выше требований этапа
(≥ 500 терминов и ≥ 1000 кейсов).

## Источники и лицензии

Все внешние источники зафиксированы по commit SHA, поэтому повторная
сборка даёт тот же результат. Точные ссылки и контрольные суммы —
в `sources.json`.

### 1. `Antropocosmist/triz-engineering-solver`

- Репозиторий: <https://github.com/Antropocosmist/triz-engineering-solver>
- Commit: `251084f171508e774507c36140af55096213ad30`
- Лицензия: MIT
- Используются: `resources/39_parameters.md`, `resources/40_principles.md`,
  `resources/76_standard_solutions.md`, `resources/contradiction_matrix.json`.
- В источнике заявлено 76 стандартов, но явно перечислены 67 правил
  (13 + 15 + 6 + 16 + 17 по классам). Импортируются именно 67 — цифра 76
  в отчётах не используется.
- Матрица содержит 1190 заполненных ячеек. Пустые и диагональные ячейки
  не импортируются.

### 2. `truinorva/open-effects-catalog`

- Репозиторий: <https://github.com/truinorva/open-effects-catalog>
- Commit: `b242bbee6bac1c91abaea06e8525eda3ff7abd3c`
- Лицензия: MIT
- 949 YAML-файлов эффектов. Все 949 попадают в глоссарий, но кейсами
  становятся только 54 эффекта со статусом `review.status = geprueft`
  (проверенные). Остальные 895 помечены `ungeprueft` и оставлены только
  как справочные термины.

### 3. Русская редакция проекта

Файлы `i18n/*_ru.json` — собственный перевод и редакция названий и
определений (40 приёмов, 39 параметров, 67 стандартов, 67 базовых
терминов). Тексты эффектов сохранены на языке источника (английский)
с указанием авторства и ссылки, так как автоматический перевод
специальной терминологии исказил бы смысл.

## Пересборка данных

Скрипт скачивает источники по закреплённым commit SHA и пишет JSON
детерминированно (без дат и случайных значений):

```powershell
python -m poetry run python scripts/import/build_triz_sources.py
```

Нужен доступ в интернет. При повторном запуске diff должен быть пустым.

## Импорт в базу

```powershell
# посмотреть наборы
python -m poetry run python scripts/import/add_glossary.py --list
python -m poetry run python scripts/import/add_cases.py --list

# импортировать всё
python -m poetry run python scripts/import/add_glossary.py
python -m poetry run python scripts/import/add_cases.py

# только выбранные наборы
python -m poetry run python scripts/import/add_glossary.py --builtin core,principles_40
python -m poetry run python scripts/import/add_cases.py --builtin standards_67
```

Импорт идемпотентен: id вычисляется как
`<category>|<sha256(term)[:16]>` (для кейсов —
`<industry>|<sha256(title)[:16]>`), поэтому повторный запуск пропускает
уже вставленные записи и не создаёт дубликатов.

Кроме встроенных наборов, скрипты принимают CSV/JSON:

```powershell
python -m poetry run python scripts/import/add_glossary.py --file my_terms.csv
python -m poetry run python scripts/import/add_cases.py --json my_cases.json
```

Поддерживаются русские заголовки (`термин`, `определение`, `категория`,
`задача`, `решение`, `методы`, `отрасль`, `источник`). Флаг
`--dry-run` проверяет файл без записи в БД.

## Eval-датасеты

Скрипт формирует срезы 10/20/50/100/200/500/1000 кейсов, детерминированно
перемешанные с балансировкой по отраслям:

```powershell
python -m poetry run python scripts/eval/prepare_eval_datasets.py
python -m poetry run python scripts/eval/prepare_eval_datasets.py --list
```

Результат — `eval_datasets/triz_<N>.json` и `eval_datasets/manifest.json`
(каталог в `.gitignore`). Каждый срез содержит `tasks`, `references`,
`ids`, `methods`, `domains`; меньшие срезы являются префиксами больших,
что позволяет сравнивать метрики на одном и том же наборе задач.
