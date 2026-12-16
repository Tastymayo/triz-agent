# backend/db/models.py
"""
Схема БД проекта ТРИЗ-Агент.

Пять таблиц:
- ``triz_terms``          — справочник терминов и понятий ТРИЗ;
- ``solution_cases``      — база кейсов (условие задачи → найденное решение);
- ``uncertain_solutions`` — очередь HITL: решения, требующие проверки эксперта;
- ``solution_cache``      — кэш результатов подбора/решения;
- ``users``               — пользователи сервиса.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import declarative_base

Base = declarative_base()


class TrizTermDB(Base):
    """Термин или понятие ТРИЗ (глоссарий)."""

    __tablename__ = "triz_terms"

    # id детерминированный: "<category>|<sha256(term)>", вычисляется в data-слое.
    # Это позволяет повторному импорту CSV не создавать дубли:
    # INSERT ... ON CONFLICT (id) DO NOTHING.
    id = Column(String, primary_key=True)
    term = Column(String, nullable=False)
    definition = Column(Text, nullable=False)
    category = Column(String, nullable=False, default="general")
    source = Column(String, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (
        # Список терминов фильтруется по категории.
        Index("ix_terms_category", "category"),
    )


class SolutionCaseDB(Base):
    """Разобранный кейс: изобретательская задача и её решение."""

    __tablename__ = "solution_cases"

    # id детерминированный: "<industry>|<sha256(title)>".
    id = Column(String, primary_key=True)
    title = Column(String, nullable=False)
    problem_text = Column(Text, nullable=False)
    solution_text = Column(Text, nullable=False)
    # Методы через запятую: "ifr,principles_40".
    methods = Column(Text, nullable=False, default="")
    industry = Column(String, nullable=False, default="general")
    source = Column(String, nullable=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (Index("ix_cases_industry", "industry"),)


class UncertainSolution(Base):
    """
    Решение, в котором система не уверена.

    Попадает в очередь HITL: эксперт подтверждает, исправляет или
    отклоняет предложенный вариант.
    """

    __tablename__ = "uncertain_solutions"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    project_name = Column(String, nullable=False)
    task_text = Column(Text, nullable=False)
    desired_result = Column(Text, nullable=False)
    proposed_solution = Column(Text, nullable=False)
    # Рекомендованные методы через запятую.
    recommended_methods = Column(Text, nullable=False, default="")
    corrected_solution = Column(Text, nullable=True)
    critic_score = Column(Float, nullable=True)
    validation_passed = Column(Boolean, default=False)
    status = Column(String, default="pending")

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    confirmed_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    __table_args__ = (
        # get_pending_examples / count_pending:
        #   WHERE status='pending' ORDER BY created_at DESC
        Index(
            "ix_uncertain_status_created_at",
            "status",
            "created_at",
        ),
        # Очередь «только непрошедшие валидацию»:
        #   WHERE validation_passed=false AND status='pending'
        Index(
            "ix_uncertain_validation_status",
            "validation_passed",
            "status",
            "created_at",
        ),
    )


class SolutionCache(Base):
    """
    Постоянный кэш результатов.

    Ключ кэша:
        (engine_used, eval_mode, model_used, task_text, desired_result)

    - ``eval_mode`` разделяет режимы baseline / methods / rag / full;
    - ``model_used`` разделяет прогоны на разных LLM, чтобы смена
      ``LLM_MODEL`` не возвращала устаревшее решение;
    - все ключевые колонки NOT NULL с сентинелом ``"unknown"``:
      SQL считает NULL-ы различными в UNIQUE, поэтому NULL-колонка
      молча разрешала бы дубли.
    """

    __tablename__ = "solution_cache"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    task_text = Column(Text, nullable=False)
    desired_result = Column(Text, nullable=False)
    solution = Column(Text, nullable=False)
    recommended_methods = Column(Text, nullable=False, default="")
    model_used = Column(
        String,
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    engine_used = Column(
        String,
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    eval_mode = Column(
        String,
        nullable=False,
        default="unknown",
        server_default="unknown",
    )
    hits = Column(Integer, default=1, nullable=False)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "engine_used",
            "eval_mode",
            "model_used",
            "task_text",
            "desired_result",
            name="unique_solution_engine_mode_model",
        ),
        # Standalone index on eval_mode: clear_cache() может фильтровать
        # только по режиму, без фильтра по задаче.
        Index("ix_cache_eval_mode", "eval_mode"),
    )


class User(Base):
    """Пользователь сервиса."""

    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    email = Column(String, unique=True, nullable=False)
    username = Column(String, unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, nullable=True)
    role = Column(String, default="user")
    is_active = Column(Boolean, default=True)

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        # unique=True уже создаёт UNIQUE-индекс для email и username,
        # поэтому отдельные Index(...) для них не нужны (иначе возможен
        # DuplicateIndex при create_all).
        Index("ix_users_role", "role"),
    )

    def __repr__(self):
        return f"<User {self.email} ({self.role})>"


class QueryHistory(Base):
    """Сохранённый запрос пользователя вместе с полным ответом.

    История хранится на сервере, поэтому переживает перезагрузку
    страницы и одинаково доступна с любого браузера. Записи разных
    пользователей изолированы по ``user_id``.
    """

    __tablename__ = "query_history"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_text = Column(Text, nullable=False)
    desired_result = Column(Text, nullable=False, default="")
    engine = Column(String, nullable=False, default="auto")
    eval_mode = Column(String, nullable=False, default="full")
    domain = Column(String, nullable=False, default="general")
    project_name = Column(String, nullable=False, default="")
    # Полный JSON-ответ /solve: решение, источники, оценки агентов.
    result_json = Column(Text, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (Index("ix_query_history_user_created", "user_id", "created_at"),)


# ---------------------------------------------------------------------------
# Перевод: память переводов, глоссарий, история и очередь HITL
# ---------------------------------------------------------------------------


class TranslationMemoryDB(Base):
    """Память переводов (TM): проверенная пара «исходник → перевод».

    Ключ — языковая пара и sha256 нормализованного исходного текста.
    Это даёт точное попадание без ложных срабатываний на похожих
    предложениях и позволяет повторно использовать перевод мгновенно.
    """

    __tablename__ = "translation_memory"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    source_lang = Column(String, nullable=False)
    target_lang = Column(String, nullable=False)
    source_hash = Column(String, nullable=False)
    source_text = Column(Text, nullable=False)
    target_text = Column(Text, nullable=False)
    quality = Column(Float, nullable=False, default=1.0)
    hits = Column(Integer, nullable=False, default=0)
    created_by = Column(
        String,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "source_lang",
            "target_lang",
            "source_hash",
            name="unique_tm_pair_hash",
        ),
        Index("ix_tm_pair_created", "source_lang", "target_lang", "created_at"),
    )


class TranslationGlossaryDB(Base):
    """Термин глоссария для конкретной языковой пары."""

    __tablename__ = "translation_glossary"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    source_lang = Column(String, nullable=False)
    target_lang = Column(String, nullable=False)
    source_term = Column(String, nullable=False)
    target_term = Column(String, nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint(
            "source_lang",
            "target_lang",
            "source_term",
            name="unique_glossary_pair_term",
        ),
        Index("ix_glossary_pair", "source_lang", "target_lang"),
    )


class TranslationUncertainDB(Base):
    """Перевод, не прошедший автопроверку и ожидающий решения человека.

    Эксперт может исправить перевод, выбрать один из вариантов ансамбля
    или отклонить запись. Подтверждённый перевод попадает в TM.
    """

    __tablename__ = "translation_uncertain"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_hash = Column(String, nullable=False)
    source_text = Column(Text, nullable=False)
    source_lang = Column(String, nullable=False)
    target_lang = Column(String, nullable=False)
    mode = Column(String, nullable=False, default="full")
    model_used = Column(String, nullable=False, default="unknown")
    proposed_translation = Column(Text, nullable=False)
    # JSON-список вариантов ансамбля: model, translation, score, reasons.
    variants_json = Column(Text, nullable=False, default="[]")
    attempts = Column(Integer, nullable=False, default=1)
    quality_score = Column(Float, nullable=True)
    reasons_json = Column(Text, nullable=False, default="[]")
    status = Column(String, nullable=False, default="pending")
    corrected_translation = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )
    resolved_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_translation_uncertain_status_created",
            "status",
            "created_at",
        ),
        Index(
            "ix_translation_uncertain_pair_status",
            "source_lang",
            "target_lang",
            "status",
        ),
    )


class TranslationHistoryDB(Base):
    """История переводов пользователя (изолирована по ``user_id``)."""

    __tablename__ = "translation_history"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(
        String,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_text = Column(Text, nullable=False)
    source_lang = Column(String, nullable=False)
    target_lang = Column(String, nullable=False)
    mode = Column(String, nullable=False, default="hybrid")
    model_used = Column(String, nullable=False, default="unknown")
    translated_text = Column(Text, nullable=False, default="")
    quality_score = Column(Float, nullable=True)
    tm_hit = Column(Boolean, nullable=False, default=False)
    hitl_required = Column(Boolean, nullable=False, default=False)
    result_json = Column(Text, nullable=False, default="{}")
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=func.now(),
    )

    __table_args__ = (
        Index(
            "ix_translation_history_user_created",
            "user_id",
            "created_at",
        ),
    )
