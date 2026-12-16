# streamlit_app/pages/2_Batch_Solve.py
"""Пакетное решение задач ТРИЗ (до 50 за раз)."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve_batch
from utils.auth_guard import require_login
from utils.helpers import format_score, short
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    render_progress,
    take_pending,
)
from utils.methods import DOMAINS, ENGINES, EVAL_MODES
from utils.render import render_details
from utils.translation_ui import render_result_translation

st.set_page_config(page_title="Пакет задач · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Пакет задач")
st.caption("По одной задаче на строку, максимум 50.")

req_key = "batch_solve"
inflight = is_inflight(req_key)

for state_key, state_default in (
    ("batch_tasks_raw", ""),
    ("batch_desired_result", ""),
    ("batch_project_name", ""),
    ("batch_engine", ENGINES[0]),
    ("batch_eval_mode", EVAL_MODES[-1]),
    ("batch_domain", DOMAINS[0]),
):
    st.session_state.setdefault(state_key, state_default)

with st.form("batch_solve"):
    raw = st.text_area(
        "Задачи",
        height=220,
        placeholder="Снизить вибрацию насоса\nУменьшить массу кронштейна\n...",
        key="batch_tasks_raw",
    )
    submitted = st.form_submit_button(
        "Решить пакет",
        type="primary",
        width="stretch",
        disabled=inflight,
    )

    with st.expander("Параметры", icon=":material/tune:"):
        left, right = st.columns(2)
        with left:
            desired_result = st.text_input(
                "Желаемый результат (общий)",
                placeholder="необязательно",
                key="batch_desired_result",
            )
        with right:
            project_name = st.text_input(
                "Проект",
                placeholder="необязательно",
                key="batch_project_name",
            )

        col1, col2, col3 = st.columns(3)
        with col1:
            engine = st.selectbox("Движок", ENGINES, key="batch_engine")
        with col2:
            eval_mode = st.selectbox(
                "Режим",
                EVAL_MODES,
                key="batch_eval_mode",
            )
        with col3:
            domain = st.selectbox("Домен", DOMAINS, key="batch_domain")

if submitted:
    tasks = [line.strip() for line in raw.splitlines() if line.strip()]
    if not tasks:
        st.warning("Добавьте хотя бы одну задачу.")
    elif len(tasks) > 50:
        st.error("Слишком много задач: максимум 50.")
    else:
        begin_request(
            req_key,
            {
                "tasks": tasks,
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
        f"Решаем {len(pending['tasks'])} задач…",
        "Задачи обрабатываются параллельно, максимум по четыре одновременно.",
    )
    result = solve_batch(**pending)
    finish_request(req_key)
    if result:
        st.session_state.batch_result = result
        st.session_state.batch_tasks = pending["tasks"]
    st.rerun()

render_api_error()

if st.session_state.get("batch_result"):
    result = st.session_state.batch_result
    tasks = st.session_state.get("batch_tasks") or []
    solutions = result.get("solutions") or []
    details = result.get("details") or []

    if len(solutions) != len(tasks):
        st.error(
            "Рассинхронизация ответа: "
            f"{len(solutions)} решений на {len(tasks)} задач."
        )
    else:
        failures = sum(1 for text in solutions if not (text or "").strip())
        if failures:
            st.warning(f"Готово {len(solutions)} из {len(tasks)}, пустых: {failures}.")
        else:
            st.success(f"Готово {len(solutions)} решений.")

        pairs = list(zip(tasks, solutions, details))
        for index, (task, solution, detail) in enumerate(pairs, start=1):
            label = f"{index}. {short(task, 70)}"
            with st.expander(label):
                st.write(f"**Задача:** {task}")
                st.write(f"**Решение:** {solution or '—'}")
                st.caption(
                    f"critic: {format_score((detail or {}).get('critic_score'))}"
                )
                if detail:
                    with st.expander("Детали"):
                        render_details(detail)

        render_result_translation(
            [text or "" for text in solutions],
            "batch_result_translate",
            allow_ensemble=False,
        )
