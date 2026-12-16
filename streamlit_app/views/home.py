# streamlit_app/views/home.py
"""Главная страница: большой запрос, параметры в раскрывашке и результат."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve
from utils.history import remember, request_key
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
from utils.navigation import page_cards
from utils.render import render_result_tabs
from utils.translation_ui import render_result_translation

st.title("ТРИЗ-Агент")
st.caption(
    "Опишите задачу — система подберёт методы ТРИЗ, найдёт похожие кейсы, "
    "проверит решение агентом-критиком и покажет источники."
)

user = st.session_state.get("user")
if not user:
    st.info("Войдите или создайте аккаунт в боковой панели, чтобы искать решения.")
    st.stop()

role = user.get("role", "user")
req_key = "home_quick_solve"
inflight = is_inflight(req_key)

# Значения по умолчанию задаём до виджетов: так selectbox не конфликтует
# с Session State, когда историю запросов подставляет load_entry().
for state_key, state_default in (
    ("home_task_text", ""),
    ("home_desired_result", ""),
    ("home_project_name", ""),
    ("home_engine", ENGINES[0]),
    ("home_eval_mode", EVAL_MODES[-1]),
    ("home_domain", DOMAINS[0]),
    ("ui_source_language", "auto"),
    ("ui_target_language", "ru"),
):
    st.session_state.setdefault(state_key, state_default)

translate_clicked = False
with st.form("quick_solve"):
    task_text = st.text_area(
        "Условие задачи",
        placeholder=(
            "Что нужно улучшить и какие есть ограничения? "
            "Например: снизить вибрацию насоса без роста стоимости"
        ),
        height=170,
        key="home_task_text",
    )
    quick_submitted = st.form_submit_button(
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
                key="home_desired_result",
            )
        with right:
            project_name = st.text_input(
                "Проект",
                placeholder="необязательно",
                key="home_project_name",
            )

        col1, col2, col3 = st.columns(3)
        with col1:
            engine = st.selectbox("Движок", ENGINES, key="home_engine")
        with col2:
            eval_mode = st.selectbox(
                "Режим",
                EVAL_MODES,
                key="home_eval_mode",
            )
        with col3:
            domain = st.selectbox("Домен", DOMAINS, key="home_domain")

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

if translate_clicked and not quick_submitted:
    if st.session_state.get("quick_result"):
        st.session_state["result_translate_requested"] = True
        st.rerun()
    st.session_state["translate_form_message"] = True
    st.rerun()

if quick_submitted:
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
        st.session_state.quick_result = result
        st.session_state.quick_key = request_key(pending)
        remember(pending, result)
    st.rerun()

render_api_error()

if st.session_state.get("quick_result"):
    current_key = request_key(
        {
            "task_text": task_text,
            "desired_result": desired_result,
            "engine": engine,
            "eval_mode": eval_mode,
            "domain": domain,
        }
    )
    if st.session_state.get("quick_key") == current_key:
        render_result_tabs(st.session_state.quick_result)
        render_result_translation(
            [st.session_state.quick_result.get("solution") or ""],
            "home_result_translate",
        )

st.divider()
st.subheader("Инструменты")
st.caption("Дополнительные режимы: пакет задач, ансамбль моделей, сравнение методов.")

cards = page_cards(role)
for start in range(0, len(cards), 3):
    columns = st.columns(3)
    for offset, spec in enumerate(cards[start : start + 3]):
        with columns[offset]:
            with st.container(key=f"card-{start + offset}"):
                st.page_link(
                    spec.path,
                    label=spec.title,
                    icon=spec.icon or None,
                )
                if spec.caption:
                    st.caption(spec.caption)
