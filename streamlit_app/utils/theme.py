# streamlit_app/utils/theme.py
"""Палитра «Тёплый Frappé» и общее CSS-оформление интерфейса.

Базовые цвета заданы в ``.streamlit/config.toml`` (``[theme]``), здесь —
то, что тема Streamlit не умеет: карточки, кнопки, вкладки, меню,
плавающий блок пользователя. CSS подключается один раз в ``app.py``.

Шаблон CSS намеренно не является f-строкой: фигурные скобки в CSS
конфликтуют с подстановками, поэтому цвета подставляются через маркеры
``{{ACCENT}}``-подобного вида (см. ``_TOKENS``).
"""

from __future__ import annotations

import streamlit as st

# Роли палитры. Используются и в CSS, и в HTML-вставках страниц.
SIDEBAR_BG = "#2B2422"
BACKGROUND = "#322A27"
CARD_BG = "#413733"
INPUT_BG = "#54473F"
BORDER = "#4D413B"
ACCENT = "#F2C6A0"
ON_ACCENT = "#2B2422"
TEXT = "#F3E9E0"
MUTED = "#B5A598"

_TOKENS = {
    "@@SIDEBAR@@": SIDEBAR_BG,
    "@@BG@@": BACKGROUND,
    "@@CARD@@": CARD_BG,
    "@@INPUT@@": INPUT_BG,
    "@@BORDER@@": BORDER,
    "@@ACCENT@@": ACCENT,
    "@@ON_ACCENT@@": ON_ACCENT,
    "@@TEXT@@": TEXT,
    "@@MUTED@@": MUTED,
}

_CSS_TEMPLATE = """
<style>
html, body, [class*="css"] {
    font-family: "Segoe UI", "Inter", system-ui, -apple-system, sans-serif;
}

.stApp {
    background-color: @@BG@@;
    color: @@TEXT@@;
}

/* Верхняя панель Streamlit не нужна: Deploy и меню скрыты в config.toml,
   а профиль пользователя рисует само приложение в правом верхнем углу. */
[data-testid="stHeader"] {
    background: transparent;
    height: 0;
}
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
#MainMenu, footer {
    display: none !important;
}

/* В минимальном режиме в тулбаре живёт только кнопка «развернуть
   сайдбар», поэтому сам тулбар скрывать нельзя. Прячем лишь возможные
   действия Streamlit Cloud. */
[data-testid="stAppDeployButton"],
[data-testid="stToolbarActions"],
[data-testid="stMainMenu"] {
    display: none !important;
}

/* Верхняя панель схлопнута по высоте, но кнопка «развернуть сайдбар»
   живёт именно в ней. Закрепляем её поверх контента, иначе после
   сворачивания боковой панели вернуть её нечем. */
[data-testid="stExpandSidebarButton"] {
    display: flex !important;
    visibility: visible !important;
    position: fixed !important;
    top: 0.7rem;
    left: 0.9rem;
    z-index: 1000000;
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-radius: 10px;
    padding: 6px;
    color: @@TEXT@@;
}
[data-testid="stExpandSidebarButton"] svg { color: @@TEXT@@; }
[data-testid="stExpandSidebarButton"]:hover {
    border-color: @@ACCENT@@;
    color: @@ACCENT@@;
}
[data-testid="stExpandSidebarButton"]:hover svg { color: @@ACCENT@@; }

.block-container {
    padding-top: 2.4rem;
    padding-bottom: 4rem;
    max-width: 1180px;
}

h1, h2, h3, h4 {
    color: @@TEXT@@;
    letter-spacing: -0.01em;
}
h1 { font-size: 2.05rem; }

a { color: @@ACCENT@@; }

/* ---------------------------------------------------------------- сайдбар */
[data-testid="stSidebar"] {
    background-color: @@SIDEBAR@@;
    border-right: 1px solid @@BORDER@@;
}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 0.3rem; }
[data-testid="stSidebar"] hr { border-color: @@BORDER@@; }

.triz-brand {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0.1rem 0 0.9rem;
}
.triz-brand-mark {
    width: 38px;
    height: 38px;
    border-radius: 12px;
    background: @@ACCENT@@;
    color: @@ON_ACCENT@@;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 800;
    font-size: 1.05rem;
    flex: 0 0 auto;
}
.triz-brand-name {
    font-size: 1.02rem;
    font-weight: 700;
    color: @@TEXT@@;
    line-height: 1.15;
}
.triz-brand-sub {
    font-size: 0.72rem;
    color: @@MUTED@@;
}

.triz-side-label {
    display: block;
    padding: 12px 0 6px;
    margin: 0;
    font-size: 0.68rem;
    letter-spacing: 0.09em;
    text-transform: uppercase;
    color: @@MUTED@@;
}

/* Streamlit по умолчанию вешает отрицательный отступ на markdown-блок:
   из-за него подпись раздела заезжала под первый пункт меню. */
.stMarkdown:has(.triz-side-label) [data-testid="stMarkdownContainer"] {
    margin-bottom: 0 !important;
}

/* Ссылки меню: и st.navigation, и st.page_link используют один компонент */
[data-testid="stSidebarNavLink"],
[data-testid="stPageLink-NavLink"] {
    border-radius: 10px;
    color: #D9CCC1;
    padding: 5px 9px;
    text-decoration: none;
}
[data-testid="stSidebarNavLink"]:hover,
[data-testid="stPageLink-NavLink"]:hover {
    background-color: @@CARD@@;
    color: @@TEXT@@;
}
[data-testid="stSidebarNavLink"][aria-current="page"],
[data-testid="stPageLink-NavLink"][aria-current="page"] {
    background-color: @@INPUT@@;
    color: @@ACCENT@@;
    font-weight: 650;
}
[data-testid="stPageLink-NavLink"][aria-current="page"] span {
    color: @@ACCENT@@;
}

/* Раздел администратора — компактная подпись */
[data-testid="stSidebar"] [data-testid="stExpander"] summary p {
    color: @@MUTED@@;
    font-size: 0.76rem;
    letter-spacing: 0.05em;
}

/* ---------------------------------------------------------------- формы */
[data-testid="stForm"] {
    background-color: #372F2B;
    border: 1px solid @@BORDER@@;
    border-radius: 18px;
    padding: 1.1rem 1.2rem 0.7rem;
}

[data-baseweb="input"],
[data-baseweb="textarea"],
[data-baseweb="select"] > div {
    background-color: @@INPUT@@ !important;
    border-color: @@BORDER@@ !important;
    color: @@TEXT@@ !important;
    border-radius: 10px !important;
}
[data-baseweb="input"]:focus-within,
[data-baseweb="textarea"]:focus-within,
[data-baseweb="select"] > div:focus-within {
    border-color: @@ACCENT@@ !important;
    box-shadow: 0 0 0 1px @@ACCENT@@ inset;
}
input, textarea {
    color: @@TEXT@@ !important;
    caret-color: @@ACCENT@@;
}
[data-baseweb="popover"] [role="listbox"] {
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-radius: 12px;
}
li[role="option"]:hover,
li[role="option"][aria-selected="true"] {
    background-color: @@INPUT@@ !important;
}

/* ---------------------------------------------------------------- кнопки */
.stButton > button,
.stDownloadButton > button,
[data-testid="stFormSubmitButton"] > button {
    background-color: @@CARD@@;
    color: @@TEXT@@;
    border: 1px solid @@BORDER@@;
    border-radius: 10px;
    transition: background-color .15s ease, border-color .15s ease, color .15s ease;
}
.stButton > button:hover,
.stDownloadButton > button:hover,
[data-testid="stFormSubmitButton"] > button:hover {
    background-color: @@INPUT@@;
    border-color: @@ACCENT@@;
    color: @@ACCENT@@;
}
button[kind="primary"],
button[kind="primaryFormSubmit"],
[data-testid="stBaseButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stFormSubmitButton"] > button[kind="primary"] {
    background-color: @@ACCENT@@ !important;
    border: 1px solid @@ACCENT@@ !important;
    color: @@ON_ACCENT@@ !important;
    font-weight: 650;
}
button[kind="primary"]:hover,
button[kind="primaryFormSubmit"]:hover,
[data-testid="stBaseButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:hover,
[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {
    background-color: #F8D8BC !important;
    border-color: #F8D8BC !important;
    color: @@ON_ACCENT@@ !important;
}
button[kind="tertiary"],
[data-testid="stBaseButton-tertiary"] {
    background-color: transparent !important;
    border-color: transparent !important;
    color: @@MUTED@@ !important;
}
button[kind="tertiary"]:hover,
[data-testid="stBaseButton-tertiary"]:hover {
    color: @@ACCENT@@ !important;
    background-color: @@CARD@@ !important;
}
button:disabled,
button[disabled] {
    opacity: 0.45 !important;
    cursor: not-allowed !important;
}

/* ---------------------------------------------------------------- вкладки */
/* Streamlit 1.68 рисует вкладки на react-aria: это div[role="tab"],
   а не button[data-baseweb="tab"]. */
[role="tablist"] {
    gap: 2px !important;
    border-bottom: 1px solid @@BORDER@@;
}
[data-testid="stTab"] {
    padding: 7px 14px 9px !important;
    border-radius: 10px 10px 0 0 !important;
    color: @@MUTED@@ !important;
    cursor: pointer;
    transition: background-color .15s ease, color .15s ease;
}
[data-testid="stTab"]:hover {
    color: @@TEXT@@ !important;
    background-color: @@CARD@@ !important;
}
[data-testid="stTab"][aria-selected="true"] {
    color: @@ACCENT@@ !important;
    font-weight: 600;
}
[data-testid="stTab"] .react-aria-SelectionIndicator {
    background-color: @@ACCENT@@ !important;
    height: 2px;
}

/* ---------------------------------------------------------------- блоки */
[data-testid="stExpander"] details {
    background-color: #3A312D;
    border: 1px solid @@BORDER@@;
    border-radius: 12px;
}
[data-testid="stExpander"] summary {
    color: @@TEXT@@;
    font-weight: 600;
    border-radius: 12px;
}
[data-testid="stExpander"] summary:hover { color: @@ACCENT@@; }

[data-testid="stMetric"] {
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-radius: 12px;
    padding: 12px 14px;
}
[data-testid="stMetricLabel"] { color: @@MUTED@@; }
[data-testid="stMetricValue"] { color: @@TEXT@@; font-size: 1.45rem; }

[data-testid="stAlertContainer"] {
    background-color: #3A312D !important;
    border: 1px solid @@BORDER@@ !important;
    border-left: 4px solid @@MUTED@@ !important;
    border-radius: 12px;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
    border-left-color: #8FAE8B !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
    border-left-color: #E0B36A !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
    border-left-color: #D98A79 !important;
}
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) {
    border-left-color: @@ACCENT@@ !important;
}
[data-testid^="stAlertContent"] p {
    color: @@TEXT@@ !important;
}

[data-testid="stDataFrame"],
[data-testid="stTable"] {
    border: 1px solid @@BORDER@@;
    border-radius: 12px;
    overflow: hidden;
}

/* ---------------------------------------------------------------- карточки */
div[class*="st-key-card-"] {
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-radius: 14px;
    padding: 14px 16px;
    min-height: 132px;
    transition: border-color .15s ease, transform .15s ease;
}
div[class*="st-key-card-"] [data-testid="stPageLink"],
div[class*="st-key-card-"] [data-testid="stPageLink"] > div,
div[class*="st-key-card-"] [data-testid="stPageLink-NavLink"] {
    width: 100%;
    min-width: 0;
}
div[class*="st-key-card-"] [data-testid="stPageLink-NavLink"] > span:last-child,
div[class*="st-key-card-"] [data-testid="stPageLink-NavLink"] [data-testid="stMarkdownContainer"] {
    min-width: 0;
    overflow: hidden;
}
div[class*="st-key-card-"] [data-testid="stPageLink-NavLink"] p {
    font-size: 0.82rem;
    white-space: normal;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
}
div[class*="st-key-card-"]:hover {
    border-color: @@ACCENT@@;
    transform: translateY(-1px);
}
div[class*="st-key-card-"] a {
    color: @@TEXT@@ !important;
    font-weight: 600;
    text-decoration: none;
}
div[class*="st-key-card-"] a:hover { color: @@ACCENT@@ !important; }
div[class*="st-key-card-"] p {
    color: @@MUTED@@;
    font-size: 0.84rem;
    margin: 0.2rem 0 0;
}

div[class*="st-key-solution-card"] {
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-left: 4px solid @@ACCENT@@;
    border-radius: 14px;
    padding: 18px 22px;
}

/* ---------------------------------------------------------------- профиль */
div[class*="st-key-user-bar"] {
    margin-top: -1.6rem;
    margin-bottom: 0.4rem;
}
div[class*="st-key-user-corner"] {
    background-color: rgba(43, 36, 34, 0.94);
    border: 1px solid @@BORDER@@;
    border-radius: 999px;
    padding: 2px 6px 2px 14px;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.28);
}
div[class*="st-key-user-corner"] [data-testid="stHorizontalBlock"] {
    align-items: center;
    gap: 0.5rem;
    flex-wrap: nowrap;
}
div[class*="st-key-user-corner"] p {
    color: @@MUTED@@;
    font-size: 0.8rem;
    white-space: nowrap;
}
div[class*="st-key-user-corner"] button {
    min-height: 30px;
    height: 30px;
    padding: 0 0.8rem;
    font-size: 0.82rem;
    border-radius: 999px;
}

/* ---------------------------------------------------------------- утилиты */
div[class*="st-key-nav-"] [data-testid="stVerticalBlock"] { gap: 2px; }
div[class*="st-key-nav-"] [data-testid="stPageLink-NavLink"] { width: 100%; }
div[class*="st-key-nav-"] button {
    justify-content: flex-start;
    text-align: left;
    min-height: 36px;
    padding: 4px 10px;
}
div[class*="st-key-nav-"] button > div { justify-content: flex-start; }
div[class*="st-key-nav-"] button p { font-size: 0.9rem; }

.triz-chip {
    display: inline-block;
    background-color: @@INPUT@@;
    color: @@TEXT@@;
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 0.78rem;
    margin: 2px 4px 2px 0;
}

.triz-ref {
    background-color: #3A312D;
    border: 1px solid @@BORDER@@;
    border-radius: 12px;
    padding: 12px 14px;
    margin-bottom: 10px;
}
.triz-ref-title { font-weight: 600; color: @@TEXT@@; margin-bottom: 4px; }
.triz-ref-text { color: #D9CCC1; font-size: 0.9rem; }
.triz-ref-meta { color: @@MUTED@@; font-size: 0.78rem; margin-top: 6px; }

/* ---------------------------------------------------------------- прогресс */
.triz-progress {
    background-color: @@CARD@@;
    border: 1px solid @@BORDER@@;
    border-radius: 14px;
    padding: 14px 16px;
    margin: 0.2rem 0 0.9rem;
}
.triz-progress-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 10px;
}
.triz-progress-label {
    color: @@TEXT@@;
    font-weight: 600;
    font-size: 0.94rem;
}
.triz-progress-hint {
    color: @@MUTED@@;
    font-size: 0.8rem;
}
.triz-progress-track {
    position: relative;
    height: 8px;
    border-radius: 999px;
    background-color: @@INPUT@@;
    overflow: hidden;
}
.triz-progress-bar {
    position: absolute;
    top: 0;
    bottom: 0;
    width: 38%;
    border-radius: 999px;
    background: linear-gradient(90deg, @@ACCENT@@, #F8D8BC);
    animation: triz-progress-slide 1.4s ease-in-out infinite;
}
@keyframes triz-progress-slide {
    0% { left: -42%; }
    100% { left: 104%; }
}
@media (prefers-reduced-motion: reduce) {
    .triz-progress-bar { animation: none; left: 31%; }
}

::-webkit-scrollbar { width: 10px; height: 10px; }
::-webkit-scrollbar-thumb { background-color: @@INPUT@@; border-radius: 999px; }
::-webkit-scrollbar-track { background-color: transparent; }
</style>
"""


def _build_css() -> str:
    css = _CSS_TEMPLATE
    for token, value in _TOKENS.items():
        css = css.replace(token, value)
    return css


def apply_theme() -> None:
    """Подключить общее оформление. Вызывается из ``app.py`` один раз."""

    st.markdown(_build_css(), unsafe_allow_html=True)
