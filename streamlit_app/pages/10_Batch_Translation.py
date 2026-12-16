# streamlit_app/pages/10_Batch_Translation.py
"""Пакетный перевод: до 50 текстов за один запрос."""

from __future__ import annotations

import streamlit as st

from utils.api_client import translate_batch
from utils.auth_guard import require_login
from utils.helpers import format_score, parse_lines, short
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_api_error,
    render_progress,
    take_pending,
)
from utils.methods import DEFAULT_SOURCE_LANGUAGE, DEFAULT_TARGET_LANGUAGE
from utils.translation_ui import (
    language_label,
    pair_label,
    render_variants,
    sync_languages_from_sidebar,
    translation_options,
)

st.set_page_config(page_title="Пакетный перевод · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Пакетный перевод")
st.caption(
    "По одному тексту на строку, максимум 50. Для всех текстов общие языковая пара, "
    "режим и модель."
)

options = translation_options()
languages = options["languages"]
target_languages = options["target_languages"]
modes = options["modes"]
models = options["models"]
sync_languages_from_sidebar(options, "trb_source_lang", "trb_target_lang")

for state_key, state_default in (
    ("trb_texts", ""),
    ("trb_source_lang", options["default_source"] or DEFAULT_SOURCE_LANGUAGE),
    ("trb_target_lang", options["default_target"] or DEFAULT_TARGET_LANGUAGE),
    ("trb_mode", "hybrid"),
    ("trb_model", models[0] if models else None),
    ("trb_use_tm", True),
    ("trb_use_glossary", True),
):
    st.session_state.setdefault(state_key, state_default)

if st.session_state.get("trb_model") not in models and models:
    st.session_state["trb_model"] = models[0]

req_key = "translate_batch"
inflight = is_inflight(req_key)

with st.form("translate_batch"):
    raw_texts = st.text_area(
        "Тексты для перевода",
        height=220,
        placeholder="The pump vibrates strongly.\nClose the valve before maintenance.",
        key="trb_texts",
    )
    submitted = st.form_submit_button(
        "Перевести пакет",
        type="primary",
        width="stretch",
        disabled=inflight,
    )

    with st.expander("Параметры", icon=":material/tune:"):
        left, right = st.columns(2)
        with left:
            source_lang = st.selectbox(
                "Исходный язык",
                list(languages.keys()),
                key="trb_source_lang",
                format_func=lambda code: languages.get(code, language_label(code)),
            )
        with right:
            target_lang = st.selectbox(
                "Целевой язык",
                list(target_languages.keys()),
                key="trb_target_lang",
                format_func=lambda code: target_languages.get(
                    code, language_label(code, target_only=True)
                ),
            )
        col1, col2 = st.columns(2)
        with col1:
            mode = st.selectbox(
                "Режим",
                list(modes.keys()),
                key="trb_mode",
                format_func=lambda code: modes.get(code, code),
            )
        with col2:
            model = st.selectbox("Модель", models, key="trb_model")
        check1, check2 = st.columns(2)
        with check1:
            use_tm = st.checkbox("Использовать память переводов (TM)", key="trb_use_tm")
        with check2:
            use_glossary = st.checkbox("Использовать глоссарий", key="trb_use_glossary")

if submitted:
    texts = parse_lines(raw_texts)
    if not texts:
        st.warning("Введите хотя бы один текст.")
    elif len(texts) > 50:
        st.warning("Максимум 50 текстов за один пакет.")
    else:
        begin_request(
            req_key,
            {
                "texts": texts,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "mode": mode,
                "model": model,
                "use_tm": use_tm,
                "use_glossary": use_glossary,
            },
        )

pending = take_pending(req_key)
if inflight:
    if pending is None:
        finish_request(req_key)
        st.rerun()
    render_progress(
        "Переводим пакет…",
        f"Текстов в пакете: {len(pending.get('texts') or [])}. "
        "Каждый текст проходит проверку качества.",
    )
    result = translate_batch(**pending)
    finish_request(req_key)
    if result:
        st.session_state.translate_batch_result = result
    st.rerun()

render_api_error()


def _render_item(index: int, item: dict) -> None:
    st.markdown(f"**{index}. {short(item.get('source_text', ''), 90)}**")
    st.write(item.get("translated_text") or "*(пустой перевод)*")
    meta = [
        f"пара: {pair_label(item.get('detected_source_lang', 'auto'), item.get('target_lang', ''))}",
        f"модель: {item.get('model_used', '—')}",
        f"оценка: {format_score(item.get('quality_score'))}",
        f"попыток: {item.get('attempts', 0)}",
    ]
    if item.get("tm_hit"):
        meta.append("из TM")
    st.caption(" · ".join(meta))
    if item.get("reasons"):
        st.caption("Причины: " + "; ".join(item["reasons"]))


result = st.session_state.get("translate_batch_result")
if result:
    items = result.get("items") or []
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Всего", result.get("total", len(items)))
    col2.metric("Проверено", result.get("passed", 0))
    col3.metric("Из TM", result.get("tm_hits", 0))
    col4.metric("В HITL", result.get("hitl_required", 0))

    tab_summary, tab_all, tab_issues = st.tabs(["Сводка", "Переводы", "Проблемные"])
    with tab_summary:
        st.write(
            "**Языковая пара:** "
            + pair_label(
                items[0].get("detected_source_lang", "auto"),
                items[0].get("target_lang", ""),
            )
            if items
            else "—"
        )
        st.write(
            "**Режим:** "
            + str((items[0].get("mode") if items else "—"))
            + " · **Модель:** "
            + str((items[0].get("model_used") if items else "—"))
        )
        for index, item in enumerate(items, start=1):
            status = "OK" if item.get("passed") else "HITL"
            if item.get("tm_hit"):
                status += " · TM"
            st.write(
                f"{index}. {short(item.get('source_text', ''), 70)} — **{status}** "
                f"({format_score(item.get('quality_score'))})"
            )

    with tab_all:
        for index, item in enumerate(items, start=1):
            with st.expander(
                f"Текст {index}: {short(item.get('source_text', ''), 60)}"
            ):
                _render_item(index, item)
                if item.get("variants"):
                    render_variants(item["variants"])

    with tab_issues:
        issues = [
            (index, item)
            for index, item in enumerate(items, start=1)
            if not item.get("passed") or item.get("hitl_required")
        ]
        if not issues:
            st.success("Все переводы прошли автоматическую проверку.")
        else:
            st.warning("Часть переводов не прошла проверку и добавлена в очередь HITL.")
            st.page_link(
                "pages/12_Translation_Memory.py",
                label="Открыть очередь HITL",
                icon=":material/fact_check:",
            )
            for index, item in issues:
                _render_item(index, item)
