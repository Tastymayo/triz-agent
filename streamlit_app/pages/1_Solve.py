# streamlit_app/pages/1_Solve.py
"""Одиночное решение задачи ТРИЗ."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve
from utils.auth_guard import require_login
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    take_pending,
)
from utils.methods import DOMAINS, ENGINES, EVAL_MODES
from utils.render import render_solution

st.set_page_config(
    page_title="Решение задачи · ТРИЗ-Агент", page_icon="🧩", layout="wide"
)
require_login()

st.title("🧩 Решение задачи")
st.caption(
    "Полный пайплайн: подбор методов ТРИЗ, гибридный поиск по базе, "
    "критик и редактор."
)

request_key = "single_solve"
inflight = is_inflight(request_key)

with st.form("single_solve"):
    task_text = st.text_area(
        "Условие задачи",
        height=140,
        placeholder="Например: снизить вибрацию насоса без роста стоимости",
        key="single_task_text",
    )
    desired_result = st.text_input(
        "Желаемый результат",
        placeholder="необязательно",
        key="single_desired_result",
    )
    col1, col2, col3 = st.columns(3)
    with col1:
        engine = st.selectbox("Движок", ENGINES, index=0, key="single_engine")
    with col2:
        eval_mode = st.selectbox(
            "Режим",
            EVAL_MODES,
            index=len(EVAL_MODES) - 1,
            key="single_eval_mode",
        )
    with col3:
        domain = st.selectbox("Домен", DOMAINS, index=0, key="single_domain")
    project_name = st.text_input(
        "Проект",
        placeholder="необязательно",
        key="single_project_name",
    )
    strict_engine = st.checkbox(
        "Строгий движок (без отката на HuggingFace)",
        value=False,
        key="single_strict_engine",
    )
    submitted = st.form_submit_button(
        "Найти решение",
        type="primary",
        use_container_width=True,
        disabled=inflight,
    )

if submitted:
    if len(task_text.strip()) < 3:
        st.warning("Условие задачи должно содержать хотя бы 3 символа.")
    else:
        begin_request(
            request_key,
            {
                "task_text": task_text,
                "desired_result": desired_result,
                "engine": engine,
                "eval_mode": eval_mode,
                "domain": domain,
                "project_name": project_name,
                "strict_engine": strict_engine,
            },
        )

pending = take_pending(request_key)
if inflight:
    if pending is None:
        finish_request(request_key)
        st.rerun()
    with st.spinner("Агенты работают… Это может занять до нескольких минут."):
        result = solve(**pending)
    finish_request(request_key)
    if result:
        st.session_state.single_result = result
    st.rerun()

render_api_error()

if st.session_state.get("single_result"):
    render_solution(st.session_state.single_result)
