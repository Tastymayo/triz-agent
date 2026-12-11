# streamlit_app/views/home.py
"""Главная страница: приветствие, быстрый запрос и ссылки на разделы."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    take_pending,
)
from utils.methods import DOMAINS, ENGINES, EVAL_MODES
from utils.navigation import page_cards
from utils.render import render_solution

st.title("🧩 ТРИЗ-Агент")
st.caption(
    "Поиск изобретательских решений: гибридный RAG по базе ТРИЗ, "
    "мультиагентная проверка и HITL."
)

user = st.session_state.get("user")
if not user:
    st.info("Войдите или создайте аккаунт в боковой панели.")
    st.stop()

role = user.get("role", "user")
request_key = "home_quick_solve"
inflight = is_inflight(request_key)

st.subheader("Быстрый запрос")
with st.form("quick_solve"):
    task_text = st.text_area(
        "Условие задачи",
        placeholder="Например: снизить вибрацию насоса без роста стоимости",
        height=100,
        key="home_task_text",
    )
    desired_result = st.text_input(
        "Желаемый результат",
        placeholder="необязательно",
        key="home_desired_result",
    )
    col1, col2, col3 = st.columns(3)
    with col1:
        engine = st.selectbox("Движок", ENGINES, index=0, key="home_engine")
    with col2:
        eval_mode = st.selectbox(
            "Режим",
            EVAL_MODES,
            index=len(EVAL_MODES) - 1,
            key="home_eval_mode",
        )
    with col3:
        domain = st.selectbox("Домен", DOMAINS, index=0, key="home_domain")
    project_name = st.text_input(
        "Проект",
        placeholder="необязательно",
        key="home_project_name",
    )
    quick_submitted = st.form_submit_button(
        "Найти решение",
        type="primary",
        use_container_width=True,
        disabled=inflight,
    )

if quick_submitted:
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
        st.session_state.quick_result = result
        st.session_state.quick_key = "|".join(
            str(pending.get(key, ""))
            for key in ("task_text", "desired_result", "engine", "eval_mode", "domain")
        )
    st.rerun()

render_api_error()

if st.session_state.get("quick_result"):
    current_key = "|".join(
        str(value) for value in (task_text, desired_result, engine, eval_mode, domain)
    )
    if st.session_state.get("quick_key") == current_key:
        render_solution(st.session_state.quick_result)

st.divider()
st.subheader("Разделы")

cards = page_cards(role)
columns = st.columns(2)
for index, spec in enumerate(cards):
    with columns[index % 2]:
        st.page_link(
            spec.path,
            label=f"{spec.icon} {spec.title}",
            help=spec.caption or None,
        )
        if spec.caption:
            st.caption(spec.caption)
