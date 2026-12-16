# streamlit_app/utils/history.py
"""История запросов и ответов пользователя.

Записи хранятся на сервере (``/history``) и изолированы по пользователю,
поэтому переживают перезагрузку страницы и не переходят к другому
профилю. В ``st.session_state`` держится только копия для текущего
пользователя: ключи имеют вид ``history::<scope>``. Клик по записи
заполняет форму на главной и сразу показывает сохранённый ответ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

import streamlit as st

from utils import api_client
from utils.helpers import short
from utils.navigation import HOME_PAGE

HISTORY_KEY = "history"
HISTORY_LIMIT = 10

_FIELDS = ("task_text", "desired_result", "engine", "eval_mode", "domain")


def request_key(payload: Dict[str, Any]) -> str:
    """Ключ, по которому результат привязывается к форме."""

    return "|".join(str(payload.get(field, "")) for field in _FIELDS)


def user_scope(user: Dict[str, Any] | None = None) -> str:
    """Идентификатор пользователя для разделения истории в сессии."""

    user = user or st.session_state.get("user") or {}
    for field in ("user_id", "id", "email", "username"):
        value = user.get(field)
        if value:
            return str(value)
    return ""


def _history_key(scope: str) -> str:
    return f"history::{scope}"


def _loaded_key(scope: str) -> str:
    return f"history_loaded::{scope}"


def _normalize_fields(entry: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "task_text": str(entry.get("task_text") or "").strip(),
        "desired_result": str(entry.get("desired_result") or ""),
        "engine": entry.get("engine") or "auto",
        "eval_mode": entry.get("eval_mode") or "full",
        "domain": entry.get("domain") or "general",
        "project_name": str(entry.get("project_name") or ""),
    }


def _format_time(created_at: Any, fallback: str = "") -> str:
    if not created_at:
        return fallback
    try:
        parsed = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
    except ValueError:
        return fallback or str(created_at)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone()
        now = datetime.now(parsed.tzinfo)
    else:
        now = datetime.now()
    if parsed.date() == now.date():
        return parsed.strftime("%H:%M")
    return parsed.strftime("%d.%m %H:%M")


def _normalize_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    fields = _normalize_fields(entry)
    result = entry.get("result")
    return {
        "id": entry.get("id"),
        "key": request_key(fields),
        **fields,
        "result": result if isinstance(result, dict) else None,
        "time": _format_time(entry.get("created_at"), entry.get("time", "")),
    }


def ensure_loaded(user: Dict[str, Any] | None = None) -> None:
    """Один раз за сессию подтянуть историю пользователя с сервера."""

    scope = user_scope(user)
    if not scope or st.session_state.get(_loaded_key(scope)):
        return

    st.session_state[_loaded_key(scope)] = True
    response = api_client.get_history(limit=HISTORY_LIMIT)
    if not isinstance(response, dict):
        return
    entries = [
        _normalize_entry(item)
        for item in response.get("entries") or []
        if isinstance(item, dict)
    ]
    st.session_state[_history_key(scope)] = entries[:HISTORY_LIMIT]


def current_history(user: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    scope = user_scope(user)
    if not scope:
        return []
    return list(st.session_state.get(_history_key(scope)) or [])


def remember(payload: Dict[str, Any], result: Dict[str, Any] | None) -> None:
    """Добавить успешный запрос с ответом в историю (дубликаты схлопываются)."""

    if not result:
        return

    scope = user_scope()
    if not scope:
        return

    fields = _normalize_fields(payload)
    entry = {
        "id": None,
        "key": request_key(fields),
        **fields,
        "result": result,
        "time": datetime.now().strftime("%H:%M"),
    }

    history = [
        item
        for item in st.session_state.get(_history_key(scope), [])
        if item.get("key") != entry["key"]
    ]
    history.insert(0, entry)
    st.session_state[_history_key(scope)] = history[:HISTORY_LIMIT]
    st.session_state[_loaded_key(scope)] = True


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
    """Блок истории запросов и ответов в боковой панели."""

    user = st.session_state.get("user")
    history = current_history(user)
    st.markdown(
        '<div class="triz-side-label">История запросов и ответов</div>',
        unsafe_allow_html=True,
    )

    if not history:
        st.caption("Здесь появятся последние задачи и сохранённые ответы.")
        return

    for index, entry in enumerate(history):
        task = entry.get("task_text", "")
        label = short(task, 32) or "Без названия"
        solution = str((entry.get("result") or {}).get("solution") or "").strip()
        help_text = f"{entry.get('time', '')} · {task}"
        if solution:
            help_text += f"\n\nСохранённый ответ: {short(solution, 240)}"
        if st.button(
            label,
            key=f"history_entry_{index}",
            help=help_text,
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
        cleared = api_client.clear_history()
        scope = user_scope(user)
        if scope:
            st.session_state[_history_key(scope)] = []
        if cleared is None:
            st.warning("Не удалось очистить историю на сервере.")
        st.rerun()
