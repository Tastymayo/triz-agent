# streamlit_app/pages/6_HITL.py
"""HITL: очередь неуверенных решений и ручные корректировки."""

from __future__ import annotations

import streamlit as st

from utils.api_client import (
    confirm_uncertain,
    get_uncertain,
    get_uncertain_stats,
    reject_uncertain,
    save_correction,
)
from utils.auth_guard import require_role
from utils.helpers import format_score
from utils.methods import TRIZ_METHODS

st.set_page_config(page_title="HITL · ТРИЗ-Агент", page_icon="👤", layout="wide")
require_role("admin", "editor")

st.title("👤 Human-in-the-Loop")
st.caption(
    "Очередь решений с низкой оценкой критика. Подтверждённые кейсы попадают в базу."
)

stats = get_uncertain_stats() or {}
col1, col2, col3 = st.columns(3)
col1.metric("Ожидают", stats.get("pending", 0))
col2.metric("Подтверждено", stats.get("confirmed", 0))
col3.metric("Отклонено", stats.get("rejected", 0))

st.divider()
with st.expander("✍️ Сохранить корректировку напрямую"):
    with st.form("manual_correction"):
        task_text = st.text_area("Условие задачи", height=90)
        desired_result = st.text_input(
            "Желаемый результат", placeholder="необязательно"
        )
        corrected_solution = st.text_area("Исправленное решение", height=140)
        methods = st.multiselect(
            "Методы",
            options=list(TRIZ_METHODS.keys()),
            format_func=lambda key: TRIZ_METHODS[key],
        )
        industry = st.text_input("Отрасль", value="general")
        save_submitted = st.form_submit_button("Сохранить кейс")
    if save_submitted:
        if len(task_text.strip()) < 3 or len(corrected_solution.strip()) < 5:
            st.warning("Задача — минимум 3 символа, решение — минимум 5.")
        else:
            result = save_correction(
                task_text=task_text.strip(),
                corrected_solution=corrected_solution.strip(),
                desired_result=desired_result.strip(),
                methods=methods,
                industry=industry.strip() or "general",
            )
            if result:
                st.success(result.get("message", "Кейс сохранён"))

st.divider()
st.subheader("Очередь на проверку")
col1, col2, col3 = st.columns([2, 1, 1])
with col1:
    project_name = st.text_input("Проект", key="hitl_project")
with col2:
    limit = st.number_input("Лимит", min_value=1, max_value=100, value=10)
with col3:
    refresh = st.button("🔄 Обновить очередь", use_container_width=True)

if refresh or "uncertain_data" not in st.session_state:
    st.session_state.uncertain_data = get_uncertain(
        project_name=project_name.strip() or None, limit=int(limit)
    )

data = st.session_state.uncertain_data or {}
examples = data.get("examples") or []
st.caption(f"Показано {len(examples)} из {data.get('total', 0)}")

if not examples:
    st.info("Очередь пуста.")

for example in examples:
    example_id = example.get("id", "")
    score = format_score(example.get("critic_score"))
    with st.expander(f"ID: {example_id[:8]}… · score: {score}"):
        st.write(f"**Проект:** {example.get('project_name') or '—'}")
        st.write(f"**Задача:** {example.get('task_text')}")
        if example.get("desired_result"):
            st.write(f"**Желаемый результат:** {example['desired_result']}")
        st.write(f"**Черновик решения:** {example.get('proposed_solution')}")
        if example.get("recommended_methods"):
            st.caption("Методы: " + ", ".join(example["recommended_methods"]))
        st.caption(
            "Валидация: "
            + ("пройдена" if example.get("validation_passed") else "не пройдена")
        )

        corrected = st.text_area(
            "Исправленное решение",
            value=example.get("proposed_solution") or "",
            height=140,
            key=f"corrected_{example_id}",
        )
        industry = st.text_input(
            "Отрасль", value="general", key=f"industry_{example_id}"
        )
        confirm_col, reject_col = st.columns(2)
        with confirm_col:
            if st.button(
                "✅ Подтвердить", key=f"confirm_{example_id}", use_container_width=True
            ):
                if len(corrected.strip()) < 5:
                    st.warning("Решение слишком короткое.")
                else:
                    result = confirm_uncertain(
                        example_id,
                        corrected_solution=corrected.strip(),
                        industry=industry.strip() or "general",
                    )
                    if result:
                        st.success(result.get("message", "Подтверждено"))
                        st.session_state.uncertain_data = None
                        st.rerun()
        with reject_col:
            if st.button(
                "❌ Отклонить", key=f"reject_{example_id}", use_container_width=True
            ):
                result = reject_uncertain(example_id)
                if result:
                    st.success(result.get("message", "Отклонено"))
                    st.session_state.uncertain_data = None
                    st.rerun()
