# ТРИЗ-Агент — ИИ-сервис для решения изобретательских задач

## Описание

Сервис помогает инженеру, студенту или изобретателю решать задачи по методологии
ТРИЗ (Теория решения изобретательских задач).

**Входные данные:**

- название проекта;
- желаемый результат (что нужно получить);
- описание задачи и существующих ограничений.

**Выходные данные:**

- ранжированный список подходящих ТРИЗ-методов с обоснованием выбора;
- пошаговый план решения задачи;
- выявленные технические и физические противоречия;
- рекомендации по усилению найденной идеи.

**Аккаунты:** регистрация и вход по email/паролю, JWT-токен, роли
`user` / `editor` / `admin` (эндпоинты `/auth/register`, `/auth/login`,
`/auth/me`).

## Цель проекта

Снизить порог входа в ТРИЗ и ускорить поиск решения за счёт:

- автоматического разбора условия задачи и формулировки противоречия;
- подбора методов (40 приёмов, АРИЗ, ИКР, вепольный анализ, ресурсный анализ,
  стандарты решения изобретательских задач);
- поиска похожих кейсов в базе знаний (RAG: BM25 + Qdrant);
- мультиагентной проверки и доработки предложенного решения;
- сбора экспертной обратной связи (Human-in-the-Loop).

## Стек технологий

- **Backend:** FastAPI, SQLAlchemy (async), Celery, Redis
- **LLM:** Ollama (qwen2.5), HuggingFace Inference API
- **RAG:** BM25 (rank-bm25) + Qdrant + RRF-фьюжн
- **Эмбеддинги:** sentence-transformers (multilingual MiniLM)
- **БД:** PostgreSQL 16, SQLite (для тестов)
- **Инфраструктура:** Docker, Docker Compose, Nginx
- **Оценка качества:** экспертная оценка, точность подбора методов
- **Тестирование:** pytest, pytest-asyncio, pytest-cov
- **Python:** 3.12

## Команда

- _Проект выполняется индивидуально._

## Статус

- [x] Этап 1: выбор темы и настройка окружения
- [x] Этап 2: каркас приложения
- [x] Этап 3: база данных и Docker
- [x] Этап 4: аутентификация
- [x] Этап 5: мультиагентная система
- [x] Этап 6: данные
- [x] Этап 7: RAG
- [x] Этап 8: LLM
- [x] Этап 9: API
- [x] Этап 10: HITL
- [x] Этап 11: Celery
- [x] Этап 12: Streamlit и Docker

## Структура проекта

```
ProjectA/
├── backend/            # исходный код приложения
│   ├── agents/         # агенты (аналитик, оркестратор, критик, редактор)
│   ├── api/            # FastAPI приложение и роуты
│   ├── core/           # конфигурация, константы, исключения
│   ├── data/           # работа с данными и эмбеддингами
│   ├── db/             # модели и сессии БД
│   ├── hitl/           # Human-in-the-Loop и активное обучение
│   ├── retrieval/      # BM25, Qdrant, гибридный поиск
│   ├── utils/          # логирование, HTTP-клиенты, безопасность
│   └── worker/         # Celery-задачи
├── streamlit_app/      # UI: главная и 8 страниц
├── tests/              # unit и integration тесты
├── infrastructure/     # Docker, nginx
├── scripts/            # импорт данных и eval-скрипты
├── eval_datasets/      # срезы для оценки качества
├── static/             # статика для nginx
├── data/import/        # исходные датасеты
├── docs/methodology/   # методички (локально, не в git)
└── logs/               # логи приложения
```

## Установка и запуск

### Ручной запуск из PowerShell

Требования: Windows 10/11, Docker Desktop с WSL2, Python 3.12.

```powershell
# 1. Перейти в каталог проекта
cd C:\Users\User\Projects\ProjectA

# 2. Поднять backend-стек: Postgres, Redis, Qdrant, Ollama, API, nginx
docker compose -f infrastructure\docker-compose.yml up -d

# 3. Дождаться готовности API (все сервисы должны быть healthy)
Invoke-WebRequest -UseBasicParsing http://localhost:8000/health

# 4. Запустить интерфейс Streamlit на :8501
& ".venv\Scripts\python.exe" -m streamlit run streamlit_app\app.py `
  --server.port 8501
```

Откройте <http://localhost:8501> и войдите или зарегистрируйтесь. Первый
`up -d` собирает образы и скачивает `qwen2.5:7b` (~5 ГБ) в volume
`triz_ollama_data`; повторные запуски модели не качают.

Остановка:

```powershell
# Ctrl+C в окне Streamlit, затем
docker compose -f infrastructure\docker-compose.yml stop
```

Логи и проверки:

```powershell
docker compose -f infrastructure\docker-compose.yml ps
docker compose -f infrastructure\docker-compose.yml logs app --tail=50
Invoke-WebRequest -UseBasicParsing http://localhost:8501/_stcore/health
```

Если зависимости ещё не установлены:

```powershell
python -m poetry install
Copy-Item .env.example .env
```

### Быстрый запуск: два клика (необязательно)

Двойной клик по `start.cmd` в корне проекта делает то же самое
автоматически:

1. проверяет Docker Engine и при необходимости сам открывает Docker Desktop
   (ждёт до 4 минут);
2. поднимает контейнеры `docker compose up -d`;
3. ждёт `/health` API (до 5 минут);
4. запускает Streamlit в фоне на `:8501`;
5. открывает браузер на <http://localhost:8501>.

Повторный запуск безопасен: уже работающие сервисы не перезапускаются,
скрипт только дожидается готовности и открывает интерфейс. Остановка —
двойной клик по `stop.cmd` (Streamlit + контейнеры; `stop.cmd
-StopDockerDesktop` дополнительно закрывает Docker Desktop).

Флаги для отладки (передаются в `scripts/start.ps1`):

```powershell
.\start.cmd -Build        # пересобрать образы перед запуском
.\start.cmd -NoBrowser    # не открывать браузер
```

Логи Streamlit: `.run\streamlit.out.log` и `.run\streamlit.err.log`
(каталог в `.gitignore`).

### Работа без интернета

После первого успешного запуска интернет для работы не нужен.

- LLM работает в локальном контейнере Ollama (`qwen2.5:7b`,
  `llama3.1:8b`), модели лежат в volume `triz_ollama_data`.
- Модель эмбеддингов `paraphrase-multilingual-MiniLM-L12-v2` вшита в образ
  на этапе сборки; в рантайме включены `HF_HUB_OFFLINE=1` и
  `TRANSFORMERS_OFFLINE=1`, поэтому приложение не обращается к
  huggingface.co. Проверено прогоном в контейнере с `--network none`:
  эмбеддинги загружаются из кэша и считаются.
- Postgres, Redis, Qdrant, nginx и UI работают на localhost.

Что всё-таки требует сети:

- первая сборка образов (`docker compose build`, `start.cmd -Build`) —
  нужны PyPI и загрузка модели эмбеддингов;
- первый запуск — скачивание образов и моделей Ollama (~5 ГБ);
- заполненные `HF_*_MODEL` (движок HuggingFace вместо Ollama) — такие
  модели не предзагружены и скачиваются при первом обращении. В текущем
  `.env` они пустые, движок — Ollama;
- служебные скрипты подготовки данных (`scripts/eval/prepare_eval_datasets.py`
  и импорт терминов/кейсов из внешних источников).


### Восстановление окружения на Windows

Если Docker Desktop или WSL пропали после переустановки/сброса,
в `infrastructure/` есть два скрипта (запуск из обычного PowerShell,
подтвердить UAC):

```powershell
# 1. Включает WSL2 и VirtualMachinePlatform, затем перезагрузка
Start-Process powershell -Verb RunAs -ArgumentList `
  '-NoProfile','-ExecutionPolicy','Bypass','-File',`
  'C:\Users\User\Projects\ProjectA\infrastructure\setup-wsl.ps1'

# 2. После перезагрузки: wsl --update; wsl --set-default-version 2
#    Устанавливает Docker Desktop
Start-Process powershell -Verb RunAs -ArgumentList `
  '-NoProfile','-ExecutionPolicy','Bypass','-File',`
  'C:\Users\User\Projects\ProjectA\infrastructure\setup-docker.ps1'
```

Скрипты пишут журнал в `setup-wsl.log` / `setup-docker.log` рядом с собой
(каталог `*.log` в `.gitignore`).

### Аутентификация

```bash
curl -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","username":"user","password":"MyPass123"}'

curl http://localhost:8000/auth/me -H "Authorization: Bearer <token>"
```

Пароль: минимум 8 символов, хотя бы одна цифра и одна заглавная буква,
не более 72 байт в UTF-8.

### Мультиагентная система

Пайплайн обработки решения:

```
Validator → Critic → (Editor → Validator → Critic)*
```

- **Validator** — rule-based проверки без LLM: пустое решение, слишком
  короткое, повтор условия, шаблонные заглушки, отказ модели, неизвестные
  методы ТРИЗ, повторы слов.
- **Critic** — LLM-as-a-Judge: релевантность, осуществимость, опора на ТРИЗ,
  ясность и общая оценка 0..10; ответ парсится сканером JSON с балансировкой
  скобок.
- **Editor** — переписывает решение по ошибкам Validator и замечаниям Critic.
  Пропускает работу, если Critic упал или исправлять нечего.
- **Supervisor** — оркестратор: адаптивный бюджет правок (3/2/1/0 в
  зависимости от оценки), откат к последнему удачному снимку при регрессии
  или сбое агента, журнал `reasoning_log`.

На Этапе 5 `Critic._call_llm` и `Editor._call_llm` — временные заглушки:
логика агентов и оркестрации тестируется без реальной LLM. Реальные вызовы
Ollama/HuggingFace подключаются на Этапе 8.

Вызов пайплайна напрямую:

```python
import asyncio

from backend.agents.supervisor import Supervisor

state = {
    "project_name": "Нагрев корпуса",
    "task_text": "Снизить нагрев корпуса прибора без вентилятора",
    "desired_result": "Корпус не нагревается выше 40 °C",
    "proposed_solution": "...",
    "recommended_methods": ["resource_analysis", "ifr"],
}

state = asyncio.run(Supervisor().process(state))
print(state["supervisor_final"], state["critic_score"])
```

### База знаний

База знаний ТРИЗ собирается из открытых источников (MIT) и хранится в
`data/import/`. Подробное описание источников, лицензий и форматов —
в [`data/import/README.md`](data/import/README.md).

| Набор | Записей |
| --- | ---: |
| Глоссарий: базовые термины | 67 |
| Глоссарий: 40 приёмов | 40 |
| Глоссарий: 39 параметров | 39 |
| Глоссарий: 67 стандартов | 67 |
| Глоссарий: эффекты (англоязычный каталог) | 949 |
| Глоссарий: физические эффекты (русская редакция) | 130 |
| Глоссарий: физические законы | 49 |
| Глоссарий: дополнительные методы ТРИЗ и ЗРТС | 19 |
| **Всего терминов** | **1360** |
| Кейсы: таблица противоречий | 1190 |
| Кейсы: стандартные решения | 67 |
| Кейсы: проверенные эффекты | 54 |
| Кейсы: физические эффекты и законы (русская редакция) | 179 |
| **Всего кейсов** | **1490** |

Русская физическая база покрывает механику, гидравлику, акустику,
теплофизику, оптику, электромагнетизм, материаловедение, биомиметику
и измерения. У каждой записи есть механизм, функции, инженерные
применения и типовая задача; из них собираются кейсы
`scripts/import/build_physics_cases.py`. Это даёт RAG русскоязычные
формулировки, совпадающие с языком запросов, и позволяет искать решения
в самых разных областях инженерии.

Импорт идемпотентен: id записи — детерминированный хеш естественного
ключа, поэтому повторный запуск не создаёт дубликатов.

```powershell
# пересобрать нормализованные JSON из закреплённых источников (нужен интернет)
python -m poetry run python scripts/import/build_triz_sources.py

# импортировать всё в БД
python -m poetry run python scripts/import/add_glossary.py
python -m poetry run python scripts/import/add_cases.py

# или только выбранные наборы
python -m poetry run python scripts/import/add_glossary.py --builtin core,principles_40
python -m poetry run python scripts/import/add_cases.py --builtin standards_67

# срезы для оценки качества (10..1000)
python -m poetry run python scripts/eval/prepare_eval_datasets.py
```

CSV/JSON-файлы своих терминов и кейсов подключаются через
`--file`/`--csv`/`--json`; русские заголовки поддерживаются.

### Гибридный поиск (RAG)

RAG-слой адаптирован под ТРИЗ: вместо языковых пар записи делятся на
виды `term` (глоссарий) и `case` (разобранные задачи). Один и тот же
`KnowledgeEntry` индексируется двумя способами:

- **BM25** (`rank_bm25.BM25Okapi`) — точные лексические совпадения,
  отдельный индекс на каждый вид, ленивая пересборка после вставки;
- **Qdrant** — семантический поиск по эмбеддингам
  `paraphrase-multilingual-MiniLM-L12-v2` (384 измерения), point id —
  детерминированный `uuid5`, поэтому повторная индексация не создаёт
  дубликатов;
- **RRF** (`k=60`) объединяет оба списка; при недоступном Qdrant поиск
  деградирует до BM25 с warning в логе.

Компоненты: `backend/data/embeddings.py`, `backend/retrieval/bm25_index.py`,
`backend/retrieval/vector_index.py`, `backend/retrieval/hybrid_retriever.py`,
`backend/data/knowledge_manager.py`. Модель загружается один раз на процесс
(класс-синглтон), веса кешируются в `~/.cache/huggingface`.

```powershell
# Qdrant поднимается вместе с остальными сервисами
docker compose -f infrastructure/docker-compose.yml up -d qdrant

# переиндексировать всю базу (2850 записей: 1360 терминов + 1490 кейсов)
python -m poetry run python scripts/import/index_knowledge.py

# только добавить отсутствующие точки, не удаляя коллекцию
python -m poetry run python scripts/import/index_knowledge.py --no-recreate

# посмотреть объёмы без индексации
python -m poetry run python scripts/import/index_knowledge.py --dry-run
```

Поиск из кода:

```python
import asyncio

from backend.data.knowledge_manager import knowledge_manager
from backend.retrieval.hybrid_retriever import hybrid_search

async def main():
    bm25 = await knowledge_manager.search_cases(
        "улучшить прочность, но ухудшается вес", top_n=3
    )
    hybrid = await hybrid_search(
        "улучшить прочность, но ухудшается вес", kind="case", top_n=3
    )
    print(bm25[0].title, hybrid[0].title)

asyncio.run(main())
```

В Docker Qdrant доступен приложению по имени сервиса `qdrant`; с хоста
порт `6333` проброшен только на `127.0.0.1`, чтобы скрипты индексации
могли работать вне контейнера.

### LLM: Ollama и HuggingFace

Заглушки `_call_llm` в `Critic` и `Editor` удалены: оба агента вызывают
реальный LLM через `Agent._call_llm` (Ollama или локальный HF).
Заголовки одинаковы для обоих движков — `seed=42`, температура 0.0 у
критика и 0.3 у редактора.

- `backend/utils/llm_client.py` — `call_ollama_with_model` для вызовов
  вне агентов (pipeline этапа 9): retry 3×5 с, снятие префикса
  `ollama/`, очистка ответа через `clean_solution`.
- `backend/data/engine_manager.py` — runtime-выбор движка: probe
  `/api/tags` с TTL 30 с, деградация Ollama → HF при
  `FALLBACK_TO_HF_ON_ERROR`, `EngineUnavailableError` (502), если
  fallback выключен. `Agent._resolve_engine` остаётся статической
  политикой этапа 5; менеджер используется слоем сервисов.
- `backend/api/routes/health.py` — readiness проверяет 4 сервиса:
  `database`, `redis`, `qdrant`, `ollama`. Любой сбой → 503.
  `_ollama_name_matches` сравнивает имена точно, а не подстрокой:
  `qwen2.5:7b` не считается доступным при наличии только
  `qwen2.5:7b-instruct`.
- `backend/api/main.py` — `close_ollama_clients()` в `lifespan.finally`,
  чтобы httpx-соединения не висели после перезапуска.
- `infrastructure/docker-compose.yml` — сервисы `redis`, `ollama`,
  `ollama-init`; volumes `triz_redis_data`, `triz_ollama_data`;
  `app` видит `ollama:11434` и `redis:6379` по именам сервисов.

Проверка:

```powershell
# модели, скачанные ollama-init
docker compose -f infrastructure/docker-compose.yml exec ollama ollama list

# readiness: все services.*.healthy = true
curl http://localhost:8000/health

# точное сравнение имён
python -m poetry run python -c "from backend.api.routes.health import _ollama_name_matches; print(_ollama_name_matches('qwen2.5:7b', 'qwen2.5:7b-instruct'))"
```

Если нужен HF-движок, заполните `HF_ANALYST_MODEL`/`HF_CRITIC_MODEL`/
`HF_EDITOR_MODEL`/`HF_SOLVER_MODEL` и задайте `TRIZ_ENGINE=huggingface`.
Пустые значения (по умолчанию) означают: `auto` использует Ollama и не
грузит 7B-модель на CPU.

### Решение задач: API (этап 9)

Сервисный слой `backend/services/pipeline.py` объединяет подбор методов
ТРИЗ, гибридный RAG, LLM и мультиагентную проверку. Роуты только
валидируют запрос и собирают ответ.

| метод | путь | назначение |
|-------|------|------------|
| POST | `/solve` | одно решение; `eval_mode`, `engine`, `strict_engine` |
| POST | `/solve/multi` | одно решение на каждый переданный метод ТРИЗ |
| POST | `/solve/batch` | до 50 задач с общим желаемым результатом |
| POST | `/solve/ensemble` | несколько моделей + Critic выбирает лучшее |
| POST/GET/DELETE | `/admin/terms*`, `/admin/cases*` | CRUD и CSV-импорт базы знаний (admin) |
| GET/DELETE | `/admin/cache/stats`, `/admin/cache/clear` | статистика и очистка кэша (admin) |

Все `/solve*` требуют JWT (`Authorization: Bearer ...`), `/admin*` —
роль `admin`. Одновременных вызовов LLM не больше 4 (семафор).

Ablation-режимы (`eval_mode`, по умолчанию `EVAL_MODE`):

```
baseline — только LLM
methods  — LLM + рекомендованные методы ТРИЗ
rag      — LLM + методы + похожие кейсы из RAG
full     — всё выше + Validator/Critic/Editor
```

Кэш решений (`solution_cache`) включается только для `domain="general"`;
ключ — движок, режим, модель, условие и желаемый результат. Повторный
запрос возвращает `cached: true` без вызова модели. Для `/solve/multi`
кэш отключён: ключ не содержит метода.

```powershell
$token = (Invoke-RestMethod -Method Post http://localhost:8000/auth/login `
  -ContentType application/json `
  -Body '{"email":"you@example.com","password":"MyPass123"}').access_token

Invoke-RestMethod -Method Post http://localhost:8000/solve `
  -Headers @{ Authorization = "Bearer $token" } `
  -ContentType application/json `
  -Body '{"task_text":"Снизить вибрацию насоса без роста стоимости","eval_mode":"full"}'
```

Если Critic поставил оценку ниже `CRITIC_PASS_THRESHOLD` или Validator
нашёл дефекты, решение попадает в `uncertain_solutions` — очередь HITL
этапа 10.

### HITL: очередь и экспертные правки (этап 10)

`backend/hitl/active_learning.py` — очередь неуверенных решений,
`backend/hitl/feedback.py` — прямое сохранение кейса. Роуты закрыты
ролью `editor` или `admin`.

| метод | путь | назначение |
|-------|------|------------|
| GET | `/hitl/uncertain` | очередь `pending` + статистика + пагинация |
| GET | `/hitl/uncertain/stats` | `{pending, confirmed, rejected}` |
| POST | `/hitl/uncertain/{id}/confirm` | исправить и добавить кейс в базу знаний |
| POST | `/hitl/uncertain/{id}/reject` | отклонить без записи в базу |
| POST | `/hitl/save-correction` | сразу добавить проверенный кейс |

Ключевые свойства:

- повторный `add_uncertain_example` для той же задачи не создаёт дубль,
  пока пример ждёт разбора;
- `confirm_correction` атомарен: INSERT кейса в `solution_cases` и
  UPDATE статуса коммитятся одной транзакцией; при сбое не остаётся ни
  кейса, ни подтверждения;
- если такой кейс уже есть, ответ `case_inserted=false`, но пример всё
  равно становится `confirmed`;
- повторное подтверждение или подтверждение после отклонения → 404
  `uncertain_example_not_found`;
- подтверждённый кейс сразу индексируется (Qdrant + BM25) и участвует
  в RAG следующих запросов.

Роль `editor` API не создаёт — её выставляют вручную:

```powershell
docker compose -f infrastructure/docker-compose.yml exec -T db `
  psql -U triz_user -d triz_db -c "UPDATE users SET role='editor' WHERE email='editor@example.com';"
```

Пример подтверждения:

```powershell
curl -X POST "http://localhost:8000/hitl/uncertain/$ID/confirm" `
  -H "Authorization: Bearer $EDITOR_TOKEN" -H "Content-Type: application/json" `
  -d '{"corrected_solution":"Добавили динамический гаситель колебаний."}'
```





### Фоновые задачи: Celery (этап 11)

`worker` и `beat` — отдельные сервисы compose. Код общий с `app`
(один Dockerfile), отличается только командой запуска.

| задача | назначение |
|--------|------------|
| `index_knowledge` | полная переиндексация базы знаний (BM25 + Qdrant) |
| `batch_solve` | пакетное решение задач, до 4 параллельно |
| `run_evaluation_async` | метрики решений: покрытие методами, token-F1, char-ngram-F1 |
| `clear_old_cache` | удаление кэша решений старше N дней |
| `add_terms_bulk` | пакетный импорт терминов + переиндексация |
| `add_cases_bulk` | пакетный импорт кейсов + переиндексация |

Команды:

```powershell
docker compose -f infrastructure/docker-compose.yml up -d --build app worker beat
docker compose -f infrastructure/docker-compose.yml ps
docker compose -f infrastructure/docker-compose.yml logs worker --tail=50
docker compose -f infrastructure/docker-compose.yml stop worker   # проверка graceful shutdown
docker compose -f infrastructure/docker-compose.yml start worker
```

`beat_schedule` раз в сутки ставит `clear_old_cache(days=30)` (это
соответствует ТЗ; в эталонной методичке расписание не настроено).

Связка HITL → Celery: `confirm_correction` и `save_correction` после
успешной вставки кейса вызывают `index_knowledge.delay()`. Ошибка
брокера логируется как warning и не отменяет уже сохранённый кейс.

Постоянный event loop в `backend/worker/tasks.py` (`_get_worker_loop`)
нужен потому, что async-движок SQLAlchemy привязан к loop'у. При
остановке worker'а сигналы Celery закрывают сначала httpx-клиенты,
затем loop; в логе видно `Worker event loop closed`, без
`RuntimeError: Event loop is closed`.

Отличия от эталонной методички (адаптация под ТРИЗ):

- `index_translation_memory` → `index_knowledge`;
- `batch_translate` → `batch_solve` (используется `safe_perform_solution`:
  ошибка одной задачи не роняет всю пачку);
- `add_glossary_bulk` → `add_terms_bulk`, `add_tm_bulk` → `add_cases_bulk`;
- вместо BLEU/chrF++ — token-F1 и char-ngram-F1, не требующие внешних
  моделей и устойчивые к русским перефразированиям.

### Streamlit UI и nginx (этап 12)

FastAPI доступен напрямую на `:8000` и через nginx на `:80`.
Streamlit запускается отдельным процессом на `:8501` и работает с API
по HTTP.

| Страница | Назначение | Роль |
|----------|------------|------|
| `app.py` | точка входа: вход/регистрация, меню и профиль | любая |
| `views/home.py` | главная: условие задачи, параметры, результат и инструменты | user |
| `1_Solve.py` | одиночное решение с деталями | user |
| `2_Batch_Solve.py` | пакет до 50 задач | user |
| `3_Ensemble.py` | несколько LLM, лучший вариант | user |
| `4_Multi_Method.py` | одна задача разными методами ТРИЗ | user |
| `5_Knowledge_Base.py` | термины и кейсы, CSV-импорт | admin |
| `6_HITL.py` | очередь, confirm/reject, ручная правка | editor/admin |
| `7_Evaluation.py` | token-F1, char-ngram-F1, покрытие методами | user |
| `8_System_Health.py` | сервисы, методы, кэш | admin |

Оформление — тёмная тёплая тема «Frappé»: цвета заданы в
`.streamlit/config.toml` (базовые токены) и `streamlit_app/utils/theme.py`
(карточки, кнопки, вкладки, меню, профиль). Иконки меню — Material
Symbols, без эмодзи.

Главная страница построена вокруг одного большого поля «Условие задачи»;
кнопка «Найти решение» — сразу под ним, а «Желаемый результат», движок,
режим, домен и проект спрятаны в раскрывающийся блок «Параметры».
Результат показывается вкладками «Решение», «Источники», «Проверка
агентов», «Оценка». Последние запросы сохраняются в истории в боковой
панели: клик по записи возвращает задачу и её результат.

Боковое меню разделено на группы «Работа» и «Администрирование»;
админская группа свёрнута и видна только ролям `editor`/`admin`.
Профиль и кнопка «Выйти» — в правом верхнем углу. Пока идёт запрос к API,
кнопка решения заблокирована, а введённые значения сохраняются.

Перед запуском пайплайна работает дешёвый L0-фильтр запросов
(`REQUEST_FILTER_ENABLED`, по умолчанию `true`). Он отклоняет код,
учебную математику, светскую беседу, стихи, перевод, клавиатурный мусор
и слишком общие формулировки — с объяснением причины и подсказкой, как
переформулировать задачу. Отказ возвращается как HTTP 422 с кодом
`request_rejected` и не тратит вызовы LLM/RAG.

Ручной запуск интерфейса (backend уже работает на `:8000`):

```powershell
# зависимости UI
& ".venv\Scripts\python.exe" -m pip install -r streamlit_app/requirements.txt

# запуск на :8501
& ".venv\Scripts\python.exe" -m streamlit run streamlit_app/app.py `
  --server.port 8501

# проверка, что сервер поднялся
Invoke-WebRequest -UseBasicParsing http://localhost:8501/_stcore/health
```

Если API доступен по другому адресу, создайте
`.streamlit/secrets.toml`:

```toml
API_URL = "http://localhost:8000"
```

Nginx поднимается вместе со стеком:

```powershell
docker compose -f infrastructure/docker-compose.yml up -d --build
docker compose -f infrastructure/docker-compose.yml ps   # 9 сервисов
curl http://localhost/health                             # через nginx
curl http://localhost/docs                               # Swagger
```

`nginx.conf` проксирует `/` и `/health` в `app:8000`, отдаёт `static/`
и ставит security-заголовки. Таймауты 600 с рассчитаны на полный
пайплайн с критиком и редактором.

### Оценка качества: eval-скрипты

```powershell
# прогон режимов baseline/methods/rag/full на срезе
python scripts/eval/run_eval.py --dataset eval_datasets/triz_10.json --no-cache

# парный bootstrap (все пары или относительно baseline)
python scripts/eval/paired_bootstrap.py --results eval_results/triz_10 --all-pairs

# таблицы summary.md/.tex, by_domain.md, significance.md
python scripts/eval/report_tables.py --results eval_results/triz_10
```

Датасеты `eval_datasets/triz_*.json` содержат `tasks`, `references`,
`methods` и `ids`. Метрики: token-F1, char-ngram-F1 (soft-аналог chrF
для русского), покрытие методами и доля сбоев. `--no-cache` отключает
кэш решений, чтобы повторный прогон не возвращал старые ответы.

Сквозной тест `tests/integration/test_end_to_end.py` проходит путь
регистрация → логин → решение → кэш → сохранение правки → очередь
HITL → подтверждение → админский список кейсов без реальной LLM.
