# streamlit_app/utils/inflight.py
"""Двухфазный запуск долгих запросов в Streamlit.

Кнопка «Найти решение» должна стать недоступной сразу после нажатия и
оставаться такой, пока API не вернёт ответ. Streamlit выполняет скрипт
сверху вниз, поэтому запрос выносится в отдельный прогон:

1. пользователь нажимает кнопку — сохраняем параметры и делаем ``st.rerun``;
2. на следующем прогоне кнопка уже отрисована с ``disabled=True``,
   после чего выполняется сам запрос;
3. флаг снимается и страница перерисовывается с результатом.
"""

from __future__ import annotations

from html import escape
from typing import Any, Dict, Optional

import streamlit as st


def _inflight_key(request_key: str) -> str:
    return f"{request_key}_inflight"


def _pending_key(request_key: str) -> str:
    return f"{request_key}_pending"


def is_inflight(request_key: str) -> bool:
    return bool(st.session_state.get(_inflight_key(request_key)))


def begin_request(request_key: str, payload: Dict[str, Any]) -> None:
    """Запомнить параметры запроса и перерисовать страницу с disabled-кнопкой."""

    st.session_state[_pending_key(request_key)] = payload
    st.session_state[_inflight_key(request_key)] = True
    st.rerun()


def take_pending(request_key: str) -> Optional[Dict[str, Any]]:
    """Достать параметры запроса (``None``, если запрос уже выполнен)."""

    return st.session_state.pop(_pending_key(request_key), None)


def finish_request(request_key: str) -> None:
    """Снять флаг «выполняется» после ответа API."""

    st.session_state[_inflight_key(request_key)] = False


def render_api_error() -> None:
    """Показать ошибку API, пережитую ``st.rerun`` после запроса."""

    message = st.session_state.pop("last_api_error", None)
    if message:
        st.error(message)


def render_progress(label: str, hint: str = "") -> None:
    """Полоса прогресса, пока API решает задачу.

    Анимация целиком на CSS, поэтому полоса продолжает двигаться, пока
    Python-скрипт заблокирован ожиданием ответа ``/solve``.
    """

    hint_html = (
        f'<span class="triz-progress-hint">{escape(hint)}</span>' if hint else ""
    )
    st.markdown(
        '<div class="triz-progress" role="status" aria-live="polite">'
        '<div class="triz-progress-head">'
        f'<span class="triz-progress-label">{escape(label)}</span>'
        f"{hint_html}"
        "</div>"
        '<div class="triz-progress-track">'
        '<div class="triz-progress-bar"></div>'
        "</div>"
        "</div>",
        unsafe_allow_html=True,
    )
