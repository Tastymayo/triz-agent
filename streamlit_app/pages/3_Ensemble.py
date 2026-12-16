# streamlit_app/pages/3_Ensemble.py
"""Ансамбль LLM: несколько моделей решают одну задачу, выбирается лучший вариант."""

from __future__ import annotations

import streamlit as st

from utils.api_client import get_health, solve_ensemble
from utils.auth_guard import require_login
from utils.helpers import format_score
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    render_progress,
    take_pending,
)
from utils.methods import DOMAINS
from utils.translation_ui import render_result_translation

st.set_page_config(page_title="Ансамбль · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Ансамбль моделей")
st.caption("Каждая модель даёт свой вариант; выбирается лучший по оценке критика.")

req_key = "ensemble_solve"
inflight = is_inflight(req_key)

health = get_health() or {}
available_models = health.get("ensemble_models") or []
if not available_models:
    st.info("Бэкенд не вернул список моделей. Укажите модели Ollama через запятую.")

default_models = available_models[:2]
with st.form("ensemble_solve"):
    task_text = st.text_area(
        "Условие задачи",
        height=170,
        placeholder="Опишите задачу: что улучшить и какие есть ограничения",
        key="ensemble_task_text",
    )
    models = st.multiselect(
        "Модели",
        options=available_models,
        default=default_models,
        help="Если список пуст, введите модели вручную ниже.",
        key="ensemble_models",
    )
    manual_models = st.text_input(
        "Модели вручную (через запятую)",
        placeholder="qwen2.5:7b, llama3.1:8b",
        key="ensemble_manual_models",
    )
    submitted = st.form_submit_button(
        "Запустить ансамбль",
        type="primary",
        width="stretch",
        disabled=inflight,
    )

    with st.expander("Параметры", icon=":material/tune:"):
        left, right = st.columns(2)
        with left:
            desired_result = st.text_input(
                "Желаемый результат",
                placeholder="необязательно",
                key="ensemble_desired_result",
            )
        with right:
            project_name = st.text_input(
                "Проект",
                placeholder="необязательно",
                key="ensemble_project_name",
            )
        domain = st.selectbox("Домен", DOMAINS, key="ensemble_domain")

if submitted:
    selected = list(models)
    if manual_models.strip():
        selected.extend(
            item.strip() for item in manual_models.split(",") if item.strip()
        )
    selected = sorted(dict.fromkeys(selected))
    if len(task_text.strip()) < 3:
        st.warning("Условие задачи слишком короткое.")
    elif not selected:
        st.warning("Выберите хотя бы одну модель.")
    else:
        begin_request(
            req_key,
            {
                "task_text": task_text,
                "models": selected,
                "desired_result": desired_result,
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
        "Модели решают задачу…",
        "Каждая модель предлагает свой вариант, затем критик оценивает их.",
    )
    result = solve_ensemble(**pending)
    finish_request(req_key)
    if result:
        st.session_state.ensemble_result = result
    st.rerun()

render_api_error()

if st.session_state.get("ensemble_result"):
    result = st.session_state.ensemble_result
    st.success(result.get("best_solution") or "(пусто)")
    st.caption(
        f"Лучшая модель: {result.get('best_model')} · "
        f"score: {format_score(result.get('best_critic_score'))}"
    )
    variants = result.get("variants") or []
    if variants:
        st.subheader("Варианты")
        for variant in variants:
            model = variant.get("model", "?")
            with st.expander(
                f"{model} · critic: {format_score(variant.get('critic_score'))}"
            ):
                st.write(variant.get("solution") or "—")
                if variant.get("critic_reasoning"):
                    st.caption(variant["critic_reasoning"])

    render_result_translation(
        [result.get("best_solution") or ""],
        "ensemble_result_translate",
    )
