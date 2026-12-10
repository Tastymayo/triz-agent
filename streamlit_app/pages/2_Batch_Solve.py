# streamlit_app/pages/2_Batch_Solve.py
"""Пакетное решение задач ТРИЗ (до 50 за раз)."""

from __future__ import annotations

import streamlit as st

from utils.api_client import solve_batch
from utils.auth_guard import require_login
from utils.helpers import format_score, short
from utils.methods import DOMAINS, ENGINES, EVAL_MODES
from utils.render import render_details

st.set_page_config(page_title="Пакет задач · ТРИЗ-Агент", page_icon="📦", layout="wide")
require_login()

st.title("📦 Пакет задач")
st.caption("По одной задаче на строку, максимум 50.")

with st.form("batch_solve"):
    raw = st.text_area(
        "Задачи",
        height=200,
        placeholder="Снизить вибрацию насоса\nУменьшить массу кронштейна\n...",
    )
    desired_result = st.text_input(
        "Желаемый результат (общий)", placeholder="необязательно"
    )
    col1, col2, col3 = st.columns(3)
    with col1:
        engine = st.selectbox("Движок", ENGINES, index=0)
    with col2:
        eval_mode = st.selectbox("Режим", EVAL_MODES, index=len(EVAL_MODES) - 1)
    with col3:
        domain = st.selectbox("Домен", DOMAINS, index=0)
    project_name = st.text_input("Проект", placeholder="необязательно")
    submitted = st.form_submit_button(
        "Решить пакет", type="primary", use_container_width=True
    )

if submitted:
    tasks = [line.strip() for line in raw.splitlines() if line.strip()]
    if not tasks:
        st.warning("Добавьте хотя бы одну задачу.")
    elif len(tasks) > 50:
        st.error("Слишком много задач: максимум 50.")
    else:
        with st.spinner(f"Решаем {len(tasks)} задач…"):
            result = solve_batch(
                tasks,
                desired_result=desired_result,
                engine=engine,
                eval_mode=eval_mode,
                domain=domain,
                project_name=project_name,
            )
        if result:
            st.session_state.batch_result = result
            st.session_state.batch_tasks = tasks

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
