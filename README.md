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
- [ ] Этап 5: мультиагентная система
- [ ] Этап 6: данные
- [ ] Этап 7: RAG
- [ ] Этап 8: LLM
- [ ] Этап 9: API
- [ ] Этап 10: HITL
- [ ] Этап 11: Celery
- [ ] Этап 12: Streamlit и Docker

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
├── tests/              # unit и integration тесты
├── infrastructure/     # Docker, nginx
├── scripts/            # служебные скрипты и импорт данных
├── data/import/        # исходные датасеты
├── docs/methodology/   # методички (локально, не в git)
└── logs/               # логи приложения
```

## Установка и запуск

```powershell
# зависимости
python -m poetry install

# копирование настроек
Copy-Item .env.example .env

# запуск сервера (http://localhost:8000/docs)
python -m poetry run python run.py

# тесты
python -m poetry run pytest tests/ -v
```

Запуск с PostgreSQL в Docker:

```powershell
cd infrastructure
# один раз: скопировать шаблон и задать пароль
Copy-Item .env.example .env

docker compose up -d --build
docker compose ps                # оба сервиса должны быть healthy
curl http://localhost:8000/health
```

Требования: Python 3.12, Poetry 2.x, Docker Desktop с WSL2,
Ollama с моделью `qwen2.5:7b`.

### Аутентификация

```bash
curl -X POST http://localhost:8000/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"user@example.com","username":"user","password":"MyPass123"}'

curl http://localhost:8000/auth/me -H "Authorization: Bearer <token>"
```

Пароль: минимум 8 символов, хотя бы одна цифра и одна заглавная буква,
не более 72 байт в UTF-8.
