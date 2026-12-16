# streamlit_app/utils/navigation.py
"""Единое описание разделов бокового меню Streamlit.

``st.navigation`` работает в режиме ``position="hidden"``: страницы
регистрируются и запускаются по URL, а само меню рисуем вручную. Так
можно поставить бренд и историю выше списка, свернуть блок
администратора и подсветить активный пункт.

Иконки — Material Symbols (``:material/...:``), а не эмодзи.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence
from urllib.parse import urlsplit

import streamlit as st

HOME_PAGE = "views/home.py"


@dataclass(frozen=True)
class PageSpec:
    """Описание одной страницы: путь, подпись, иконка и допустимые роли."""

    path: str
    title: str
    caption: str = ""
    icon: str = ""
    url_path: str = ""
    roles: Optional[Sequence[str]] = field(default=None)

    def allowed_for(self, role: str) -> bool:
        return self.roles is None or role in self.roles


USER_SECTION = "Работа"
ADMIN_SECTION = "Администрирование"

SECTION_PAGES: Dict[str, List[PageSpec]] = {
    USER_SECTION: [
        PageSpec(
            HOME_PAGE,
            "Главная",
            "Быстрый запрос и обзор",
            icon=":material/home:",
        ),
        PageSpec(
            "pages/1_Solve.py",
            "Решение задачи",
            "Полный пайплайн с деталями",
            icon=":material/lightbulb:",
            url_path="solve",
        ),
        PageSpec(
            "pages/2_Batch_Solve.py",
            "Пакет задач",
            "До 50 задач за раз",
            icon=":material/library_books:",
            url_path="batch",
        ),
        PageSpec(
            "pages/3_Ensemble.py",
            "Ансамбль моделей",
            "Несколько LLM, лучший вариант",
            icon=":material/groups:",
            url_path="ensemble",
        ),
        PageSpec(
            "pages/4_Multi_Method.py",
            "Несколько методов",
            "Одна задача разными методами ТРИЗ",
            icon=":material/alt_route:",
            url_path="methods",
        ),
        PageSpec(
            "pages/7_Evaluation.py",
            "Оценка решений",
            "Метрики решений",
            icon=":material/insights:",
            url_path="evaluation",
        ),
        PageSpec(
            "pages/12_Translation_Memory.py",
            "TM",
            "Память переводов, глоссарий, HITL и метрики",
            icon=":material/bookmarks:",
            url_path="translate-memory",
        ),
    ],
    ADMIN_SECTION: [
        PageSpec(
            "pages/5_Knowledge_Base.py",
            "База знаний",
            "Термины и кейсы",
            icon=":material/menu_book:",
            url_path="knowledge",
            roles=("admin",),
        ),
        PageSpec(
            "pages/6_HITL.py",
            "HITL",
            "Очередь экспертной проверки",
            icon=":material/fact_check:",
            url_path="hitl",
            roles=("admin", "editor"),
        ),
        PageSpec(
            "pages/8_System_Health.py",
            "Состояние системы",
            "Сервисы и кэш",
            icon=":material/monitor_heart:",
            url_path="health",
            roles=("admin",),
        ),
    ],
}


# Страницы перевода остаются доступными по прямым ссылкам, но в боковом
# меню и на главной не показываются: перевод встроен в панель параметров
# после получения результата запроса.
HIDDEN_SECTION = "_hidden"
HIDDEN_PAGES: List[PageSpec] = [
    PageSpec(
        "pages/9_Translation.py",
        "Перевод",
        icon=":material/translate:",
        url_path="translate",
    ),
    PageSpec(
        "pages/10_Batch_Translation.py",
        "Пакетный перевод",
        icon=":material/text_snippet:",
        url_path="translate-batch",
    ),
    PageSpec(
        "pages/11_Ensemble_Translation.py",
        "Ансамбль переводов",
        icon=":material/compare_arrows:",
        url_path="translate-ensemble",
    ),
]


def visible_pages(role: str) -> Dict[str, List[PageSpec]]:
    """Разделы и страницы, доступные указанной роли."""

    result: Dict[str, List[PageSpec]] = {}
    for section, specs in SECTION_PAGES.items():
        allowed = [spec for spec in specs if spec.allowed_for(role)]
        if allowed:
            result[section] = allowed
    return result


def build_navigation(role: str) -> Dict[str, List[st.Page]]:
    """Собрать аргумент для скрытого ``st.navigation``."""

    navigation: Dict[str, List[st.Page]] = {}
    for section, specs in visible_pages(role).items():
        navigation[section] = [
            st.Page(
                spec.path,
                title=spec.title,
                icon=spec.icon or None,
                url_path=spec.url_path or None,
                default=spec.path == HOME_PAGE,
            )
            for spec in specs
        ]
    hidden = [spec for spec in HIDDEN_PAGES if spec.allowed_for(role)]
    if hidden:
        navigation[HIDDEN_SECTION] = [
            st.Page(
                spec.path,
                title=spec.title,
                icon=spec.icon or None,
                url_path=spec.url_path or None,
            )
            for spec in hidden
        ]
    return navigation


def current_slug() -> str:
    """Первый сегмент пути из адреса страницы ("" для главной)."""

    try:
        url = st.context.url or ""
    except Exception:  # noqa: BLE001 - контекст недоступен в тестах
        return ""
    return urlsplit(url).path.strip("/").split("/")[0]


def _nav_item(spec: PageSpec, active: bool) -> None:
    """Пункт меню кнопкой: так проще подсветить активную страницу."""

    if st.button(
        spec.title,
        key=f"nav-{spec.url_path or 'home'}",
        icon=spec.icon or None,
        type="primary" if active else "tertiary",
        width="stretch",
    ):
        st.switch_page(spec.path)


def render_user_nav(role: str) -> None:
    """Раздел «Работа» в боковой панели."""

    sections = visible_pages(role)
    slug = current_slug()
    st.markdown(
        f'<div class="triz-side-label">{USER_SECTION}</div>',
        unsafe_allow_html=True,
    )
    with st.container(key="nav-user"):
        for spec in sections.get(USER_SECTION, []):
            _nav_item(spec, spec.url_path == slug)


def render_admin_nav(role: str) -> None:
    """Свёрнутый блок администратора: обычному пользователю не виден."""

    admin_specs = visible_pages(role).get(ADMIN_SECTION, [])
    if not admin_specs:
        return

    slug = current_slug()
    admin_open = slug in {spec.url_path for spec in admin_specs}
    with st.expander(
        ADMIN_SECTION,
        expanded=admin_open,
        icon=":material/admin_panel_settings:",
    ):
        with st.container(key="nav-admin"):
            for spec in admin_specs:
                _nav_item(spec, spec.url_path == slug)


def page_cards(role: str, include_home: bool = False) -> List[PageSpec]:
    """Плоский список страниц для карточек на главной."""

    cards: List[PageSpec] = []
    for specs in visible_pages(role).values():
        for spec in specs:
            if not include_home and spec.path == HOME_PAGE:
                continue
            cards.append(spec)
    return cards
