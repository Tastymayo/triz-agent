# streamlit_app/utils/translation_ui.py
"""Общие элементы страниц перевода: справочники и отображение результата."""

from __future__ import annotations

from typing import Any, Dict, List

import streamlit as st

from utils import api_client
from utils.helpers import format_score, short
from utils.inflight import (
    begin_request,
    finish_request,
    is_inflight,
    render_progress,
    take_pending,
)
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

    data = api_client.get_translation_options() or {}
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
            st.success("Перевод найден в TM.")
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


def _render_batch_item(index: int, item: Dict[str, Any]) -> None:
    st.markdown(f"**{index}. {short(item.get('source_text', ''), 90)}**")
    st.write(item.get("translated_text") or "*(пустой перевод)*")
    meta = [
        "пара: "
        + pair_label(
            item.get("detected_source_lang") or "auto",
            item.get("target_lang", ""),
        ),
        f"модель: {item.get('model_used', '—')}",
        f"оценка: {format_score(item.get('quality_score'))}",
        f"попыток: {item.get('attempts', 0)}",
    ]
    if item.get("tm_hit"):
        meta.append("из TM")
    st.caption(" · ".join(meta))
    if item.get("reasons"):
        st.caption("Причины: " + "; ".join(item["reasons"]))


def render_batch_translation_result(result: Dict[str, Any]) -> None:
    """Результат пакетного перевода: сводка, все тексты и проблемные."""

    if not result:
        return
    items = result.get("items") or []
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Всего", result.get("total", len(items)))
    col2.metric("Проверено", result.get("passed", 0))
    col3.metric("Из TM", result.get("tm_hits", 0))
    col4.metric("В HITL", result.get("hitl_required", 0))

    tab_summary, tab_all, tab_issues = st.tabs(["Сводка", "Переводы", "Проблемные"])
    with tab_summary:
        if items:
            first = items[0]
            st.write(
                "**Языковая пара:** "
                + pair_label(
                    first.get("detected_source_lang") or "auto",
                    first.get("target_lang", ""),
                )
            )
            st.write(
                "**Режим:** "
                + str(first.get("mode") or "—")
                + " · **Модель:** "
                + str(first.get("model_used") or "—")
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
                _render_batch_item(index, item)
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
                label="Открыть TM",
                icon=":material/fact_check:",
            )
            for index, item in issues:
                _render_batch_item(index, item)


def render_result_translation(
    texts: List[str],
    prefix: str,
    *,
    allow_ensemble: bool = True,
) -> None:
    """Перевод результата запроса в раскрывающейся панели параметров.

    Вызывается после получения результата на страницах решения. Настройки
    перевода (языки, режим, модель/ансамбль, TM и глоссарий) живут здесь,
    а язык по умолчанию берётся из раскрывающейся панели «Параметры»
    запроса. Кнопку «Перевести» в параметрах запроса обслуживает флаг
    ``result_translate_requested``.
    """

    cleaned = [str(text).strip() for text in texts if text and str(text).strip()]
    if not cleaned:
        return

    options = translation_options()
    languages = options["languages"]
    target_languages = options["target_languages"]
    modes = options["modes"]
    models = options["models"]

    source_key = f"{prefix}_source_lang"
    target_key = f"{prefix}_target_lang"
    mode_key = f"{prefix}_mode"
    models_key = f"{prefix}_models"
    model_key = f"{prefix}_model"
    tm_key = f"{prefix}_use_tm"
    glossary_key = f"{prefix}_use_glossary"
    result_key = f"{prefix}_result"
    req_key = f"{prefix}_translate"

    sync_languages_from_sidebar(options, source_key, target_key)
    for key, default in (
        (source_key, options["default_source"] or DEFAULT_SOURCE_LANGUAGE),
        (target_key, options["default_target"] or DEFAULT_TARGET_LANGUAGE),
        (mode_key, "hybrid"),
        (tm_key, True),
        (glossary_key, True),
    ):
        st.session_state.setdefault(key, default)

    if allow_ensemble:
        st.session_state.setdefault(models_key, models[:1])
        chosen_models = [
            name for name in (st.session_state.get(models_key) or []) if name in models
        ]
        if not chosen_models and models:
            chosen_models = models[:1]
            st.session_state[models_key] = chosen_models
    else:
        st.session_state.setdefault(model_key, models[0] if models else None)
        if st.session_state.get(model_key) not in models and models:
            st.session_state[model_key] = models[0]
        chosen_models = [st.session_state.get(model_key)] if models else []

    form_trigger = bool(st.session_state.pop("result_translate_requested", False))
    inflight = is_inflight(req_key)
    submitted = False

    with st.expander(
        "Параметры перевода",
        expanded=form_trigger,
        icon=":material/translate:",
    ):
        st.caption(
            "Перевести результат запроса при необходимости. "
            "Язык по умолчанию берётся из параметров запроса."
        )
        with st.form(f"{prefix}_form"):
            left, right = st.columns(2)
            with left:
                source_lang = st.selectbox(
                    "Исходный язык",
                    list(languages.keys()),
                    key=source_key,
                    format_func=lambda code: languages.get(code, language_label(code)),
                )
            with right:
                target_lang = st.selectbox(
                    "Целевой язык",
                    list(target_languages.keys()),
                    key=target_key,
                    format_func=lambda code: target_languages.get(
                        code, language_label(code, target_only=True)
                    ),
                )

            col1, col2 = st.columns(2)
            with col1:
                mode = st.selectbox(
                    "Режим перевода",
                    list(modes.keys()),
                    key=mode_key,
                    format_func=lambda code: modes.get(code, code),
                )
            with col2:
                if allow_ensemble:
                    chosen_models = st.multiselect(
                        "Модель / модели ансамбля",
                        models,
                        key=models_key,
                        help=(
                            "Одна модель — обычный перевод; несколько — "
                            "ансамбль с выбором лучшего варианта."
                        ),
                    )
                else:
                    st.selectbox(
                        "Модель",
                        models,
                        key=model_key,
                        disabled=not models,
                    )

            check1, check2 = st.columns(2)
            with check1:
                use_tm = st.checkbox(
                    "Использовать память переводов (TM)",
                    key=tm_key,
                )
            with check2:
                use_glossary = st.checkbox(
                    "Использовать глоссарий",
                    key=glossary_key,
                )
            submitted = st.form_submit_button(
                "Перевести",
                type="primary",
                width="stretch",
                disabled=inflight,
            )

        if form_trigger:
            submitted = True

        if submitted:
            if not chosen_models:
                st.warning("Выберите хотя бы одну модель.")
            else:
                begin_request(
                    req_key,
                    {
                        "source_lang": source_lang,
                        "target_lang": target_lang,
                        "mode": mode,
                        "models": list(chosen_models),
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
            "Модель переводит текст, проверяет качество и при необходимости "
            "повторяет попытку.",
        )
        request_models = pending.get("models") or []
        common = {
            "source_lang": pending["source_lang"],
            "target_lang": pending["target_lang"],
            "mode": pending["mode"],
            "use_tm": pending["use_tm"],
            "use_glossary": pending["use_glossary"],
        }
        if len(cleaned) == 1 and allow_ensemble and len(request_models) > 1:
            result = api_client.translate_ensemble(
                text=cleaned[0],
                models=request_models,
                **common,
            )
        elif len(cleaned) == 1 and allow_ensemble:
            result = api_client.translate(
                text=cleaned[0],
                model=request_models[0] if request_models else None,
                **common,
            )
        else:
            result = api_client.translate_batch(
                texts=cleaned,
                model=request_models[0] if request_models else None,
                **common,
            )
        finish_request(req_key)
        if result:
            st.session_state[result_key] = result
        st.rerun()

    result = st.session_state.get(result_key)
    if result:
        if result.get("items") is not None:
            render_batch_translation_result(result)
        else:
            render_translation_result(result)
