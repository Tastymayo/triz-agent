# streamlit_app/utils/navigation.py
"""Единое описание разделов бокового меню Streamlit.

Список страниц хранится в одном месте: из него собираются и
``st.navigation``, и карточки-ссылки на главной. Русские названия и
разделение «Пользователь» / «Разработчик / администратор» задаются здесь.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import streamlit as st

HOME_PAGE = "views/home.py"


@dataclass(frozen=True)
class PageSpec:
    """Описание одной страницы: путь, подпись, иконка и допустимые роли."""

    path: str
    title: str
    icon: str
    caption: str = ""
    roles: Optional[Sequence[str]] = field(default=None)

    def allowed_for(self, role: str) -> bool:
        return self.roles is None or role in self.roles


USER_SECTION = "Пользователь"
ADMIN_SECTION = "Разработчик / администратор"

SECTION_PAGES: Dict[str, List[PageSpec]] = {
    USER_SECTION: [
        PageSpec(HOME_PAGE, "Главная", "🏠", "Быстрый запрос и обзор"),
        PageSpec(
            "pages/1_Solve.py",
            "Решение задачи",
            "🧩",
            "Полный пайплайн с деталями",
        ),
        PageSpec("pages/2_Batch_Solve.py", "Пакет задач", "📦", "До 50 задач за раз"),
        PageSpec(
            "pages/3_Ensemble.py",
            "Ансамбль моделей",
            "🎛️",
            "Несколько LLM, лучший вариант",
        ),
        PageSpec(
            "pages/4_Multi_Method.py",
            "Несколько методов",
            "🧠",
            "Одна задача разными методами ТРИЗ",
        ),
        PageSpec("pages/7_Evaluation.py", "Оценка решений", "📊", "Метрики решений"),
    ],
    ADMIN_SECTION: [
        PageSpec(
            "pages/5_Knowledge_Base.py",
            "База знаний",
            "📚",
            "Термины и кейсы",
            roles=("admin",),
        ),
        PageSpec(
            "pages/6_HITL.py",
            "HITL",
            "👤",
            "Очередь экспертной проверки",
            roles=("admin", "editor"),
        ),
        PageSpec(
            "pages/8_System_Health.py",
            "Состояние системы",
            "❤️",
            "Сервисы и кэш",
            roles=("admin",),
        ),
    ],
}


def visible_pages(role: str) -> Dict[str, List[PageSpec]]:
    """Разделы и страницы, доступные указанной роли."""

    result: Dict[str, List[PageSpec]] = {}
    for section, specs in SECTION_PAGES.items():
        allowed = [spec for spec in specs if spec.allowed_for(role)]
        if allowed:
            result[section] = allowed
    return result


def build_navigation(role: str) -> Dict[str, List[st.Page]]:
    """Собрать аргумент для ``st.navigation`` с русскими названиями."""

    navigation: Dict[str, List[st.Page]] = {}
    for section, specs in visible_pages(role).items():
        navigation[section] = [
            st.Page(
                spec.path,
                title=spec.title,
                icon=spec.icon,
                default=spec.path == HOME_PAGE,
            )
            for spec in specs
        ]
    return navigation


def page_cards(role: str, include_home: bool = False) -> List[PageSpec]:
    """Плоский список страниц для карточек на главной."""

    cards: List[PageSpec] = []
    for specs in visible_pages(role).values():
        for spec in specs:
            if not include_home and spec.path == HOME_PAGE:
                continue
            cards.append(spec)
    return cards
