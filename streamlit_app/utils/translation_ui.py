# streamlit_app/utils/translation_ui.py
"""Общие элементы страниц перевода: справочники и отображение результата."""

from __future__ import annotations

from typing import Any, Dict, List

import streamlit as st

from utils.api_client import get_translation_options
from utils.helpers import format_score
from utils.methods import (
    DEFAULT_SOURCE_LANGUAGE,
    DEFAULT_TARGET_LANGUAGE,
    DEFAULT_TRANSLATION_MODELS,
    LANGUAGES,
    TARGET_LANGUAGES,
    TRANSLATION_MODES,
)


def translation_options() -> Dict[str, Any]:
    """Справочники с API; при недоступности — локальные значения."""

    data = get_translation_options() or {}
    languages = data.get("languages") or LANGUAGES
    target_languages = data.get("target_languages") or TARGET_LANGUAGES
    raw_modes = data.get("modes") or [
        {"code": code, "label": label} for code, label in TRANSLATION_MODES.items()
    ]
    modes = {
        item["code"]: item.get("label", item["code"])
        for item in raw_modes
        if isinstance(item, dict) and item.get("code")
    }
    models = data.get("models") or DEFAULT_TRANSLATION_MODELS
    return {
        "languages": languages,
        "target_languages": target_languages,
        "modes": modes or dict(TRANSLATION_MODES),
        "models": list(models),
        "default_source": data.get("default_source") or DEFAULT_SOURCE_LANGUAGE,
        "default_target": data.get("default_target") or DEFAULT_TARGET_LANGUAGE,
    }


def sync_languages_from_sidebar(
    options: Dict[str, Any],
    source_key: str,
    target_key: str,
) -> None:
    """Подставить язык из сайдбара при его смене, не затирая выбор страницы."""

    for sidebar_key, form_key, allowed in (
        ("ui_source_language", source_key, options["languages"]),
        ("ui_target_language", target_key, options["target_languages"]),
    ):
        sidebar_value = st.session_state.get(sidebar_key)
        marker_key = f"_sync_{form_key}"
        if sidebar_value and st.session_state.get(marker_key) != sidebar_value:
            if sidebar_value in allowed:
                st.session_state[form_key] = sidebar_value
            st.session_state[marker_key] = sidebar_value


def language_label(code: str, target_only: bool = False) -> str:
    table = TARGET_LANGUAGES if target_only else LANGUAGES
    return table.get(code, code)


def pair_label(source_lang: str, target_lang: str) -> str:
    return f"{language_label(source_lang)} → {language_label(target_lang, True)}"


def render_variants(variants: List[Dict[str, Any]]) -> None:
    if not variants:
        return
    st.markdown("**Варианты моделей**")
    for variant in variants:
        passed = "прошёл проверку" if variant.get("passed") else "не прошёл проверку"
        st.write(
            f"- **{variant.get('model', '—')}** · "
            f"оценка {format_score(variant.get('quality_score'))} · {passed}"
        )
        st.write(variant.get("translated_text") or "*(пусто)*")
        reasons = variant.get("reasons") or []
        if reasons:
            st.caption("Причины: " + "; ".join(reasons))


def render_translation_result(result: Dict[str, Any]) -> None:
    """Результат перевода: вкладки «Перевод», «Параметры», «Качество»."""

    if not result:
        return

    if result.get("hitl_required"):
        st.warning(
            "Перевод не прошёл автоматическую проверку после нескольких попыток "
            "и добавлен в очередь HITL: его можно исправить, выбрать вариант или отменить."
        )
        st.page_link(
            "pages/12_Translation_Memory.py",
            label="Открыть очередь HITL",
            icon=":material/fact_check:",
        )

    tab_text, tab_params, tab_quality = st.tabs(["Перевод", "Параметры", "Качество"])

    with tab_text:
        if result.get("tm_hit"):
            st.success("Перевод найден в памяти переводов (TM).")
        st.markdown(result.get("translated_text") or "*(пустой перевод)*")
        with st.expander("Исходный текст"):
            st.write(result.get("source_text") or "")
        if result.get("variants"):
            render_variants(result["variants"])

    with tab_params:
        st.write(
            "**Языковая пара:** "
            + pair_label(
                result.get("detected_source_lang") or result.get("source_lang", "auto"),
                result.get("target_lang", DEFAULT_TARGET_LANGUAGE),
            )
        )
        if result.get("source_lang") == "auto" and result.get("detected_source_lang"):
            st.caption(
                "Исходный язык определён автоматически: "
                + language_label(result["detected_source_lang"])
            )
        st.write(
            "**Режим:** "
            + TRANSLATION_MODES.get(result.get("mode", ""), result.get("mode", "—"))
        )
        st.write(f"**Модель:** {result.get('model_used') or '—'}")
        glossary = result.get("glossary_terms_used") or []
        if glossary:
            st.write("**Термины глоссария:** " + ", ".join(glossary))
        else:
            st.caption("Термины глоссария не применялись.")

    with tab_quality:
        col1, col2, col3 = st.columns(3)
        col1.metric("Оценка", format_score(result.get("quality_score")))
        col2.metric("Попыток", result.get("attempts", 0))
        col3.metric("Проверка", "пройдена" if result.get("passed") else "не пройдена")
        reasons = result.get("reasons") or []
        if reasons:
            st.write("**Причины:**")
            for reason in reasons:
                st.write(f"- {reason}")
        elif result.get("passed"):
            st.caption("Автоматическая проверка замечаний не нашла.")
