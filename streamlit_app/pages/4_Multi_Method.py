# streamlit_app/pages/4_Multi_Method.py
"""Одна задача — несколько методов ТРИЗ."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve_multi
from utils.auth_guard import require_login
from utils.helpers import format_score
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    take_pending,
)
from utils.methods import DOMAINS, ENGINES, TRIZ_METHODS
from utils.render import render_details

st.set_page_config(
    page_title="Несколько методов · ТРИЗ-Агент", page_icon="🧠", layout="wide"
)
require_login()

st.title("🧠 Несколько методов")
st.caption("Одна задача решается выбранными методами ТРИЗ; результаты сравнимы.")

request_key = "multi_solve"
inflight = is_inflight(request_key)

with st.form("multi_solve"):
    task_text = st.text_area(
        "Условие задачи",
        height=140,
        placeholder="Опишите задачу",
        key="multi_task_text",
    )
    desired_result = st.text_input(
        "Желаемый результат",
        placeholder="необязательно",
        key="multi_desired_result",
    )
    methods = st.multiselect(
        "Методы ТРИЗ",
        options=list(TRIZ_METHODS.keys()),
        format_func=lambda key: TRIZ_METHODS[key],
        default=["contradiction_matrix", "ifr"],
        key="multi_methods",
    )
    col1, col2 = st.columns(2)
    with col1:
        engine = st.selectbox("Движок", ENGINES, index=0, key="multi_engine")
    with col2:
        domain = st.selectbox("Домен", DOMAINS, index=0, key="multi_domain")
    project_name = st.text_input(
        "Проект",
        placeholder="необязательно",
        key="multi_project_name",
    )
    submitted = st.form_submit_button(
        "Решить методами",
        type="primary",
        use_container_width=True,
        disabled=inflight,
    )

if submitted:
    if len(task_text.strip()) < 3:
        st.warning("Условие задачи слишком короткое.")
    elif not methods:
        st.warning("Выберите хотя бы один метод.")
    else:
        begin_request(
            request_key,
            {
                "task_text": task_text,
                "methods": methods,
                "desired_result": desired_result,
                "engine": engine,
                "domain": domain,
                "project_name": project_name,
            },
        )

pending = take_pending(request_key)
if inflight:
    if pending is None:
        finish_request(request_key)
        st.rerun()
    with st.spinner(f"Решаем {len(pending['methods'])} методами…"):
        result = solve_multi(**pending)
    finish_request(request_key)
    if result:
        st.session_state.multi_result = result
    st.rerun()

render_api_error()

if st.session_state.get("multi_result"):
    result = st.session_state.multi_result
    solutions = result.get("solutions") or {}
    details = result.get("details") or {}
    for method, solution in solutions.items():
        title = TRIZ_METHODS.get(method, method)
        detail = details.get(method) or {}
        st.subheader(title)
        st.success(solution or "(пусто)")
        st.caption(f"critic: {format_score(detail.get('critic_score'))}")
        with st.expander("Детали"):
            render_details(detail)
