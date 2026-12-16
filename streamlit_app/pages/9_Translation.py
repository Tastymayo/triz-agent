# streamlit_app/pages/9_Translation.py
"""Одиночный перевод текста с выбором языка, режима и модели."""

from __future__ import annotations

import streamlit as st

from utils.api_client import translate
from utils.auth_guard import require_login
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
    render_translation_result,
    sync_languages_from_sidebar,
    translation_options,
)

st.set_page_config(page_title="Перевод · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Перевод")
st.caption(
    "Перевод текста с выбором языковой пары, режима и модели. "
    "Доступны глоссарий, память переводов и проверка качества."
)

options = translation_options()
languages = options["languages"]
target_languages = options["target_languages"]
modes = options["modes"]
models = options["models"]

# Язык из боковой панели — значение по умолчанию; ручной выбор на странице
# сохраняется, пока пользователь сам не изменит настройку в сайдбаре.
sync_languages_from_sidebar(options, "tr_source_lang", "tr_target_lang")

for state_key, state_default in (
    ("tr_text", ""),
    ("tr_source_lang", options["default_source"] or DEFAULT_SOURCE_LANGUAGE),
    ("tr_target_lang", options["default_target"] or DEFAULT_TARGET_LANGUAGE),
    ("tr_mode", "hybrid"),
    ("tr_model", models[0] if models else None),
    ("tr_use_tm", True),
    ("tr_use_glossary", True),
):
    st.session_state.setdefault(state_key, state_default)

if st.session_state.get("tr_model") not in models and models:
    st.session_state["tr_model"] = models[0]

req_key = "translate_single"
inflight = is_inflight(req_key)

with st.form("translate_single"):
    text = st.text_area(
        "Текст для перевода",
        height=220,
        placeholder=(
            "Вставьте текст на исходном языке. "
            "Например: The pump vibrates strongly at high load."
        ),
        key="tr_text",
    )
    submitted = st.form_submit_button(
        "Перевести",
        type="primary",
        width="stretch",
        disabled=inflight,
    )

    with st.expander("Параметры", icon=":material/tune:"):
        st.caption("Языковая пара, режим и модель перевода.")
        left, right = st.columns(2)
        with left:
            source_lang = st.selectbox(
                "Исходный язык",
                list(languages.keys()),
                key="tr_source_lang",
                format_func=lambda code: languages.get(code, language_label(code)),
            )
        with right:
            target_lang = st.selectbox(
                "Целевой язык",
                list(target_languages.keys()),
                key="tr_target_lang",
                format_func=lambda code: target_languages.get(
                    code, language_label(code, target_only=True)
                ),
            )

        col1, col2 = st.columns(2)
        with col1:
            mode = st.selectbox(
                "Режим",
                list(modes.keys()),
                key="tr_mode",
                format_func=lambda code: modes.get(code, code),
            )
        with col2:
            model = st.selectbox(
                "Модель",
                models,
                key="tr_model",
                disabled=not models,
            )

        check1, check2 = st.columns(2)
        with check1:
            use_tm = st.checkbox(
                "Использовать память переводов (TM)",
                key="tr_use_tm",
            )
        with check2:
            use_glossary = st.checkbox(
                "Использовать глоссарий",
                key="tr_use_glossary",
            )

if submitted:
    if not text.strip():
        st.warning("Введите текст для перевода.")
    else:
        begin_request(
            req_key,
            {
                "text": text,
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
        "Перевод…",
        "Модель переводит текст, проверяет качество и при необходимости повторяет попытку.",
    )
    result = translate(**pending)
    finish_request(req_key)
    if result:
        st.session_state.translate_single_result = result
    st.rerun()

render_api_error()

result = st.session_state.get("translate_single_result")
if result:
    render_translation_result(result)
