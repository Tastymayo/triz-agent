# streamlit_app/pages/11_Ensemble_Translation.py
"""Ансамблевый перевод: несколько моделей одновременно, лучший вариант."""

from __future__ import annotations

import streamlit as st

from utils.api_client import translate_ensemble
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

st.set_page_config(page_title="Ансамбль переводов · ТРИЗ-Агент", layout="wide")
require_login()

st.title("Ансамбль переводов")
st.caption(
    "Один текст переводят несколько моделей одновременно. "
    "Система оценивает варианты и выбирает лучший; при неудаче — очередь HITL."
)

options = translation_options()
languages = options["languages"]
target_languages = options["target_languages"]
modes = options["modes"]
models = options["models"]
sync_languages_from_sidebar(options, "tre_source_lang", "tre_target_lang")

for state_key, state_default in (
    ("tre_text", ""),
    ("tre_source_lang", options["default_source"] or DEFAULT_SOURCE_LANGUAGE),
    ("tre_target_lang", options["default_target"] or DEFAULT_TARGET_LANGUAGE),
    ("tre_mode", "full"),
    ("tre_models", models[:2]),
    ("tre_use_tm", True),
    ("tre_use_glossary", True),
):
    st.session_state.setdefault(state_key, state_default)

selected = [
    name for name in (st.session_state.get("tre_models") or []) if name in models
]
if not selected and models:
    selected = models[:2]
    st.session_state["tre_models"] = selected

req_key = "translate_ensemble"
inflight = is_inflight(req_key)

with st.form("translate_ensemble"):
    text = st.text_area(
        "Текст для перевода",
        height=200,
        placeholder="The pump vibrates strongly at high load.",
        key="tre_text",
    )
    submitted = st.form_submit_button(
        "Перевести ансамблем",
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
                key="tre_source_lang",
                format_func=lambda code: languages.get(code, language_label(code)),
            )
        with right:
            target_lang = st.selectbox(
                "Целевой язык",
                list(target_languages.keys()),
                key="tre_target_lang",
                format_func=lambda code: target_languages.get(
                    code, language_label(code, target_only=True)
                ),
            )

        chosen_models = st.multiselect(
            "Модели ансамбля",
            models,
            key="tre_models",
            help="Выберите две или более моделей для сравнения вариантов.",
        )
        mode = st.selectbox(
            "Режим",
            list(modes.keys()),
            key="tre_mode",
            format_func=lambda code: modes.get(code, code),
        )
        check1, check2 = st.columns(2)
        with check1:
            use_tm = st.checkbox("Использовать память переводов (TM)", key="tre_use_tm")
        with check2:
            use_glossary = st.checkbox("Использовать глоссарий", key="tre_use_glossary")

if submitted:
    if not text.strip():
        st.warning("Введите текст для перевода.")
    elif not chosen_models:
        st.warning("Выберите хотя бы одну модель.")
    else:
        begin_request(
            req_key,
            {
                "text": text,
                "models": chosen_models,
                "source_lang": source_lang,
                "target_lang": target_lang,
                "mode": mode,
                "use_tm": use_tm,
                "use_glossary": use_glossary,
            },
        )

pending = take_pending(req_key)
if inflight:
    if pending is None:
        finish_request(req_key)
        st.rerun()
    model_list = pending.get("models") or []
    render_progress(
        "Модели переводят…",
        f"Одновременно работают моделей: {len(model_list)}. "
        "Затем варианты оцениваются и сравниваются.",
    )
    result = translate_ensemble(**pending)
    finish_request(req_key)
    if result:
        st.session_state.translate_ensemble_result = result
    st.rerun()

render_api_error()

result = st.session_state.get("translate_ensemble_result")
if result:
    render_translation_result(result)
