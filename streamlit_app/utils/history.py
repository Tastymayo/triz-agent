# streamlit_app/utils/history.py
"""История запросов текущей сессии.

Полноценный серверный журнал не нужен: Streamlit хранит последние
запросы пользователя в ``st.session_state``. Клик по записи заполняет
форму на главной и сразу показывает сохранённый результат.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

from utils.helpers import short
from utils.navigation import HOME_PAGE

HISTORY_KEY = "history"
HISTORY_LIMIT = 8

_FIELDS = ("task_text", "desired_result", "engine", "eval_mode", "domain")


def request_key(payload: Dict[str, Any]) -> str:
    """Ключ, по которому результат привязывается к форме."""

    return "|".join(str(payload.get(field, "")) for field in _FIELDS)


def remember(payload: Dict[str, Any], result: Dict[str, Any] | None) -> None:
    """Добавить успешный запрос в историю (дубликаты схлопываются)."""

    if not result:
        return

    entry = {
        "key": request_key(payload),
        "task_text": str(payload.get("task_text", "")).strip(),
        "desired_result": payload.get("desired_result", ""),
        "engine": payload.get("engine", "auto"),
        "eval_mode": payload.get("eval_mode", "full"),
        "domain": payload.get("domain", "general"),
        "project_name": payload.get("project_name", ""),
        "result": result,
        "time": datetime.now().strftime("%H:%M"),
    }

    history: List[Dict[str, Any]] = [
        item
        for item in st.session_state.get(HISTORY_KEY, [])
        if item.get("key") != entry["key"]
    ]
    history.insert(0, entry)
    st.session_state[HISTORY_KEY] = history[:HISTORY_LIMIT]


def load_entry(entry: Dict[str, Any]) -> None:
    """Перенести запись истории в форму на главной."""

    st.session_state["home_task_text"] = entry.get("task_text", "")
    st.session_state["home_desired_result"] = entry.get("desired_result", "")
    st.session_state["home_engine"] = entry.get("engine", "auto")
    st.session_state["home_eval_mode"] = entry.get("eval_mode", "full")
    st.session_state["home_domain"] = entry.get("domain", "general")
    st.session_state["home_project_name"] = entry.get("project_name", "")
    st.session_state["quick_result"] = entry.get("result")
    st.session_state["quick_key"] = entry.get("key")


def render_history() -> None:
    """Блок истории в боковой панели."""

    history: List[Dict[str, Any]] = st.session_state.get(HISTORY_KEY) or []
    st.markdown(
        '<div class="triz-side-label">История запросов</div>',
        unsafe_allow_html=True,
    )

    if not history:
        st.caption("Здесь появятся последние задачи.")
        return

    for index, entry in enumerate(history):
        task = entry.get("task_text", "")
        label = short(task, 32) or "Без названия"
        if st.button(
            label,
            key=f"history_entry_{index}",
            help=f"{entry.get('time', '')} · {task}",
            width="stretch",
        ):
            load_entry(entry)
            st.switch_page(HOME_PAGE)

    if st.button(
        "Очистить историю",
        key="history_clear",
        type="tertiary",
        width="stretch",
    ):
        st.session_state[HISTORY_KEY] = []
        st.rerun()
