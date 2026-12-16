# streamlit_app/pages/1_Solve.py
"""Одиночное решение задачи ТРИЗ."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve
from utils.auth_guard import require_login
from utils.history import remember
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    render_progress,
    take_pending,
)
from utils.methods import (
    DOMAINS,
    ENGINES,
    EVAL_MODES,
    LANGUAGES,
    TARGET_LANGUAGES,
)
from utils.render import render_result_tabs
from utils.translation_ui import render_result_translation

st.set_page_config(page_title="Решение задачи · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Решение задачи")
st.caption(
    "Полный пайплайн: подбор методов ТРИЗ, гибридный поиск по базе, "
    "критик и редактор."
)

req_key = "single_solve"
inflight = is_inflight(req_key)

for state_key, state_default in (
    ("single_task_text", ""),
    ("single_desired_result", ""),
    ("single_project_name", ""),
    ("single_engine", ENGINES[0]),
    ("single_eval_mode", EVAL_MODES[-1]),
    ("single_domain", DOMAINS[0]),
    ("single_strict_engine", False),
    ("ui_source_language", "auto"),
    ("ui_target_language", "ru"),
):
    st.session_state.setdefault(state_key, state_default)

translate_clicked = False
with st.form("single_solve"):
    task_text = st.text_area(
        "Условие задачи",
        height=170,
        placeholder=(
            "Что нужно улучшить и какие есть ограничения? "
            "Например: снизить вибрацию насоса без роста стоимости"
        ),
        key="single_task_text",
    )
    submitted = st.form_submit_button(
        "Найти решение",
        type="primary",
        width="stretch",
        disabled=inflight,
    )

    with st.expander("Параметры", icon=":material/tune:"):
        st.caption("Для большинства задач значения по умолчанию подходят.")
        left, right = st.columns(2)
        with left:
            desired_result = st.text_input(
                "Желаемый результат",
                placeholder="необязательно",
                key="single_desired_result",
            )
        with right:
            project_name = st.text_input(
                "Проект",
                placeholder="необязательно",
                key="single_project_name",
            )

        col1, col2, col3 = st.columns(3)
        with col1:
            engine = st.selectbox("Движок", ENGINES, key="single_engine")
        with col2:
            eval_mode = st.selectbox(
                "Режим",
                EVAL_MODES,
                key="single_eval_mode",
            )
        with col3:
            domain = st.selectbox("Домен", DOMAINS, key="single_domain")

        strict_engine = st.checkbox(
            "Строгий движок (без отката на HuggingFace)",
            key="single_strict_engine",
        )

        st.divider()
        st.caption("Язык перевода результата")
        lang_left, lang_right = st.columns(2)
        with lang_left:
            st.selectbox(
                "Исходный язык",
                list(LANGUAGES.keys()),
                key="ui_source_language",
                format_func=lambda code: LANGUAGES.get(code, code),
            )
        with lang_right:
            st.selectbox(
                "Целевой язык",
                list(TARGET_LANGUAGES.keys()),
                key="ui_target_language",
                format_func=lambda code: TARGET_LANGUAGES.get(code, code),
            )
        translate_clicked = st.form_submit_button(
            "Перевести",
            icon=":material/translate:",
            width="stretch",
        )

if st.session_state.pop("translate_form_message", None):
    st.warning("Сначала получите решение, затем нажмите «Перевести».")

if translate_clicked and not submitted:
    if st.session_state.get("single_result"):
        st.session_state["result_translate_requested"] = True
        st.rerun()
    st.session_state["translate_form_message"] = True
    st.rerun()

if submitted:
    if len(task_text.strip()) < 3:
        st.warning("Условие задачи должно содержать хотя бы 3 символа.")
    else:
        begin_request(
            req_key,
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

pending = take_pending(req_key)
if inflight:
    if pending is None:
        finish_request(req_key)
        st.rerun()
    render_progress(
        "Агенты работают…",
        "Подбор методов ТРИЗ, поиск по базе знаний, критик и редактор. "
        "Обычно занимает 1–3 минуты.",
    )
    result = solve(**pending)
    finish_request(req_key)
    if result:
        st.session_state.single_result = result
        remember(pending, result)
    st.rerun()

render_api_error()

if st.session_state.get("single_result"):
    render_result_tabs(st.session_state.single_result)
    render_result_translation(
        [st.session_state.single_result.get("solution") or ""],
        "solve_result_translate",
    )
