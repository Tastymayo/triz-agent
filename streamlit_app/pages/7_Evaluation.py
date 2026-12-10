# streamlit_app/pages/7_Evaluation.py
"""Оценка решений: покрытие методами, token-F1 и char-ngram-F1."""

from __future__ import annotations

import json

import streamlit as st

from utils.api_client import run_evaluation
from utils.auth_guard import require_login

st.set_page_config(page_title="Оценка · ТРИЗ-Агент", page_icon="📊", layout="wide")
require_login()

st.title("📊 Оценка решений")
st.caption(
    "Token-F1 и char-ngram-F1 считаются, только если заданы эталоны. "
    "Покрытие методами — всегда."
)


def _render_metrics(result: dict) -> None:
    col1, col2, col3 = st.columns(3)
    col1.metric("Решений", result.get("total", 0))
    col2.metric("Непустых", result.get("non_empty", 0))
    col3.metric(
        "Покрытие методами",
        f"{float(result.get('method_coverage', 0.0)) * 100:.1f}%",
    )

    if "token_f1" in result:
        col1, col2 = st.columns(2)
        col1.metric("Token-F1", f"{result['token_f1']:.4f}")
        col2.metric("Char-ngram-F1", f"{result['char_ngram_f1']:.4f}")

    col1, col2 = st.columns(2)
    col1.metric("Средняя длина", result.get("avg_solution_length", 0))
    col2.metric("Методов на решение", result.get("avg_methods_per_solution", 0))
    unique = result.get("unique_methods") or []
    if unique:
        st.caption("Уникальные методы: " + ", ".join(unique))


tab_upload, tab_manual = st.tabs(["Загрузить JSON", "Ручной ввод"])

with tab_upload:
    uploaded = st.file_uploader(
        "JSON с полями hypotheses/references/methods", type="json"
    )
    if uploaded is not None and st.button("Посчитать метрики"):
        try:
            payload = json.loads(uploaded.getvalue().decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            st.error(f"Не удалось разобрать JSON: {exc}")
        else:
            hypotheses = payload.get("hypotheses") or []
            references = payload.get("references") or None
            methods = payload.get("methods") or None
            if not hypotheses:
                st.warning("В файле нет поля hypotheses.")
            else:
                result = run_evaluation(
                    hypotheses=hypotheses,
                    references=references,
                    methods=methods,
                )
                if result:
                    _render_metrics(result)

with tab_manual:
    col1, col2 = st.columns(2)
    with col1:
        hyp_raw = st.text_area("Гипотезы (по строке)", height=160)
    with col2:
        ref_raw = st.text_area("Эталоны (по строке)", height=160)
    methods_raw = st.text_area(
        "Методы по гипотезам (строка = методы через запятую)", height=90
    )
    if st.button("Посчитать метрики", key="manual_eval"):
        hypotheses = [line.strip() for line in hyp_raw.splitlines() if line.strip()]
        references = [line.strip() for line in ref_raw.splitlines() if line.strip()]
        method_rows = [
            [item.strip() for item in line.split(",") if item.strip()]
            for line in methods_raw.splitlines()
            if line.strip()
        ]
        if not hypotheses:
            st.warning("Добавьте хотя бы одну гипотезу.")
        elif references and len(references) != len(hypotheses):
            st.error(
                f"Число эталонов ({len(references)}) не совпадает с числом "
                f"гипотез ({len(hypotheses)})."
            )
        elif method_rows and len(method_rows) != len(hypotheses):
            st.error(
                f"Число строк методов ({len(method_rows)}) не совпадает с "
                f"числом гипотез ({len(hypotheses)})."
            )
        else:
            result = run_evaluation(
                hypotheses=hypotheses,
                references=references or None,
                methods=method_rows or None,
            )
            if result:
                _render_metrics(result)
