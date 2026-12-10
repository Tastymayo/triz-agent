# streamlit_app/pages/5_Knowledge_Base.py
"""База знаний ТРИЗ: термины и кейсы (только администратор)."""

from __future__ import annotations

import streamlit as st

from utils.api_client import (
    add_case,
    add_term,
    delete_case,
    delete_term,
    import_cases_csv,
    import_terms_csv,
    list_cases,
    list_terms,
)
from utils.auth_guard import require_role
from utils.helpers import entry_id, short
from utils.methods import TRIZ_METHODS

st.set_page_config(page_title="База знаний · ТРИЗ-Агент", page_icon="📚", layout="wide")
require_role("admin")

st.title("📚 База знаний")
st.caption("Термины и кейсы. Изменения сразу индексируются в BM25 и Qdrant.")

tab_terms, tab_cases = st.tabs(["Термины", "Кейсы"])

# ---------------------------------------------------------------------------
# Термины
# ---------------------------------------------------------------------------
with tab_terms:
    if "terms_data" not in st.session_state:
        st.session_state.terms_data = None

    with st.form("add_term"):
        st.subheader("Добавить термин")
        term = st.text_input("Термин")
        definition = st.text_area("Определение", height=90)
        category = st.text_input("Категория", value="general")
        source = st.text_input("Источник", placeholder="необязательно")
        term_submitted = st.form_submit_button("Добавить термин")
    if term_submitted:
        if not term.strip() or not definition.strip():
            st.warning("Термин и определение обязательны.")
        else:
            result = add_term(
                term=term.strip(),
                definition=definition.strip(),
                category=category.strip() or "general",
                source=source.strip() or None,
            )
            if result:
                st.success(result.get("message", "Добавлено"))
                st.session_state.terms_data = None

    csv_file = st.file_uploader("Импорт CSV терминов", type="csv", key="terms_csv")
    if csv_file is not None and st.button("Импортировать термины"):
        result = import_terms_csv(csv_file)
        if result:
            st.success(
                f"Строк: {result.get('total')}, вставлено: {result.get('inserted')}"
            )
            st.session_state.terms_data = None

    st.divider()
    col1, col2, col3 = st.columns([2, 2, 1])
    with col1:
        term_category = st.text_input("Фильтр по категории", key="term_cat")
    with col2:
        term_limit = st.number_input(
            "Лимит", min_value=1, max_value=1000, value=50, key="term_limit"
        )
    with col3:
        refresh_terms = st.button("🔄 Обновить", use_container_width=True)

    if st.session_state.terms_data is None or refresh_terms:
        st.session_state.terms_data = list_terms(
            category=term_category.strip() or None, limit=int(term_limit)
        )

    data = st.session_state.terms_data or {}
    entries = data.get("entries") or []
    st.caption(f"Всего терминов: {data.get('total', 0)}")
    if entries:
        st.dataframe(
            [
                {
                    "id": entry_id(entry),
                    "Термин": entry.get("title"),
                    "Определение": short(entry.get("text", ""), 120),
                    "Категория": entry.get("industry"),
                }
                for entry in entries
            ],
            use_container_width=True,
            hide_index=True,
        )
        labels = {
            entry_id(
                entry
            ): f"{entry.get('title')} · {short(entry.get('text', ''), 40)}"
            for entry in entries
        }
        selected = st.selectbox(
            "Удалить термин", options=list(labels), format_func=labels.get
        )
        confirm = st.checkbox(
            "Подтверждаю удаление термина",
            key=f"term_delete_confirm_{selected}",
        )
        if st.button("Удалить термин", disabled=not confirm):
            if delete_term(selected):
                st.success("Удалено")
                st.session_state.terms_data = None
                st.rerun()
    else:
        st.info("Термины не найдены.")

# ---------------------------------------------------------------------------
# Кейсы
# ---------------------------------------------------------------------------
with tab_cases:
    if "cases_data" not in st.session_state:
        st.session_state.cases_data = None

    with st.form("add_case"):
        st.subheader("Добавить кейс")
        title = st.text_input("Название")
        problem_text = st.text_area("Проблема", height=90)
        solution_text = st.text_area("Решение", height=110)
        case_methods = st.multiselect(
            "Методы",
            options=list(TRIZ_METHODS.keys()),
            format_func=lambda key: TRIZ_METHODS[key],
        )
        industry = st.text_input("Отрасль", value="general")
        case_source = st.text_input("Источник", placeholder="необязательно")
        case_submitted = st.form_submit_button("Добавить кейс")
    if case_submitted:
        if not title.strip() or not problem_text.strip() or not solution_text.strip():
            st.warning("Название, проблема и решение обязательны.")
        else:
            result = add_case(
                title=title.strip(),
                problem_text=problem_text.strip(),
                solution_text=solution_text.strip(),
                methods=case_methods,
                industry=industry.strip() or "general",
                source=case_source.strip() or None,
            )
            if result:
                st.success(result.get("message", "Добавлено"))
                st.session_state.cases_data = None

    csv_cases = st.file_uploader("Импорт CSV кейсов", type="csv", key="cases_csv")
    if csv_cases is not None and st.button("Импортировать кейсы"):
        result = import_cases_csv(csv_cases)
        if result:
            st.success(
                f"Строк: {result.get('total')}, вставлено: {result.get('inserted')}"
            )
            st.session_state.cases_data = None

    st.divider()
    col1, col2, col3 = st.columns([2, 2, 1])
    with col1:
        case_industry = st.text_input("Фильтр по отрасли", key="case_industry")
    with col2:
        case_limit = st.number_input(
            "Лимит", min_value=1, max_value=1000, value=50, key="case_limit"
        )
    with col3:
        refresh_cases = st.button(
            "🔄 Обновить", use_container_width=True, key="refresh_cases"
        )

    if st.session_state.cases_data is None or refresh_cases:
        st.session_state.cases_data = list_cases(
            industry=case_industry.strip() or None, limit=int(case_limit)
        )

    data = st.session_state.cases_data or {}
    entries = data.get("entries") or []
    st.caption(f"Всего кейсов: {data.get('total', 0)}")
    if entries:
        st.dataframe(
            [
                {
                    "id": entry_id(entry),
                    "Название": entry.get("title"),
                    "Проблема": short(entry.get("text", ""), 100),
                    "Решение": short(entry.get("solution", ""), 100),
                    "Отрасль": entry.get("industry"),
                    "Методы": entry.get("methods"),
                }
                for entry in entries
            ],
            use_container_width=True,
            hide_index=True,
        )
        labels = {
            entry_id(
                entry
            ): f"{entry.get('title')} · {short(entry.get('text', ''), 40)}"
            for entry in entries
        }
        selected = st.selectbox(
            "Удалить кейс", options=list(labels), format_func=labels.get
        )
        confirm = st.checkbox(
            "Подтверждаю удаление кейса",
            key=f"case_delete_confirm_{selected}",
        )
        if st.button("Удалить кейс", disabled=not confirm):
            if delete_case(selected):
                st.success("Удалено")
                st.session_state.cases_data = None
                st.rerun()
    else:
        st.info("Кейсы не найдены.")
