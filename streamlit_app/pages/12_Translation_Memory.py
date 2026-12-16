# streamlit_app/pages/12_Translation_Memory.py
"""Память переводов, глоссарий, очередь HITL, история и метрики."""

from __future__ import annotations

import streamlit as st

from utils.api_client import (
    add_translation_glossary,
    add_translation_memory,
    clear_translation_history,
    confirm_translation_hitl,
    delete_translation_glossary,
    delete_translation_memory,
    get_translation_history,
    get_translation_hitl,
    get_translation_hitl_stats,
    get_translation_metrics,
    list_translation_glossary,
    list_translation_memory,
    reject_translation_hitl,
)
from utils.auth_guard import require_login
from utils.helpers import format_score, short
from utils.methods import TARGET_LANGUAGES
from utils.translation_ui import language_label, pair_label

st.set_page_config(page_title="Память переводов · ТРИЗ-Агент", layout="wide")
user = require_login()
role = user.get("role", "user")
can_edit_hitl = role in ("admin", "editor")
can_edit_glossary = can_edit_hitl

st.title("Память переводов")
st.caption("TM, глоссарий, очередь HITL, история переводов и необязательные метрики.")

_ALL = "all"
_LANG_CODES = list(TARGET_LANGUAGES.keys())


def _lang_filter(label: str, key: str) -> str:
    value = st.selectbox(
        label,
        [_ALL, *_LANG_CODES],
        key=key,
        format_func=lambda code: (
            "Все языки" if code == _ALL else language_label(code, target_only=True)
        ),
    )
    return "" if value == _ALL else value


def _pair_selectors(prefix: str) -> tuple[str, str]:
    col1, col2 = st.columns(2)
    with col1:
        source = st.selectbox(
            "Исходный язык",
            _LANG_CODES,
            key=f"{prefix}_source",
            format_func=lambda code: language_label(code, target_only=True),
        )
    with col2:
        target = st.selectbox(
            "Целевой язык",
            _LANG_CODES,
            index=min(1, len(_LANG_CODES) - 1),
            key=f"{prefix}_target",
            format_func=lambda code: language_label(code, target_only=True),
        )
    return source, target


tab_tm, tab_glossary, tab_hitl, tab_history, tab_metrics = st.tabs(
    ["Память переводов", "Глоссарий", "HITL", "История", "Метрики"]
)

# ---------------------------------------------------------------------------
# TM
# ---------------------------------------------------------------------------
with tab_tm:
    st.subheader("Память переводов (TM)")
    st.caption(
        "Точные совпадения исходного текста возвращаются мгновенно. "
        "Успешные переводы и подтверждённые HITL-исправления сохраняются автоматически."
    )
    col1, col2, col3 = st.columns([1, 1, 2])
    with col1:
        tm_source = _lang_filter("Исходный язык", "tm_filter_source")
    with col2:
        tm_target = _lang_filter("Целевой язык", "tm_filter_target")
    with col3:
        tm_query = st.text_input("Поиск по тексту", key="tm_query")

    data = (
        list_translation_memory(
            source_lang=tm_source or None,
            target_lang=tm_target or None,
            query=tm_query.strip() or None,
        )
        or {}
    )
    entries = data.get("entries") or []
    st.caption(f"Найдено записей: {data.get('total', len(entries))}")

    with st.expander("Добавить запись в TM", icon=":material/add:"):
        with st.form("tm_add"):
            tm_src, tm_tgt = _pair_selectors("tm_add")
            tm_src_text = st.text_area("Исходный текст", height=90)
            tm_tgt_text = st.text_area("Перевод", height=90)
            tm_submitted = st.form_submit_button("Сохранить в TM")
        if tm_submitted:
            if tm_src == tm_tgt:
                st.warning("Исходный и целевой языки должны различаться.")
            elif len(tm_src_text.strip()) < 1 or len(tm_tgt_text.strip()) < 1:
                st.warning("Заполните исходный текст и перевод.")
            else:
                result = add_translation_memory(
                    source_lang=tm_src,
                    target_lang=tm_tgt,
                    source_text=tm_src_text.strip(),
                    target_text=tm_tgt_text.strip(),
                )
                if result:
                    st.success("Запись сохранена.")
                    st.rerun()

    if not entries:
        st.info("Память переводов пуста.")
    for entry in entries:
        entry_id = entry.get("id", "")
        with st.expander(
            f"{pair_label(entry.get('source_lang', ''), entry.get('target_lang', ''))} · "
            f"{short(entry.get('source_text', ''), 70)}"
        ):
            st.write(f"**Исходник:** {entry.get('source_text', '')}")
            st.write(f"**Перевод:** {entry.get('target_text', '')}")
            st.caption(
                f"Оценка: {format_score(entry.get('quality'))} · "
                f"Использований: {entry.get('hits', 0)} · "
                f"Создано: {str(entry.get('created_at') or '')[:19]}"
            )
            if st.button(
                "Удалить запись", key=f"tm_delete_{entry_id}", type="tertiary"
            ):
                if delete_translation_memory(entry_id):
                    st.success("Запись удалена.")
                    st.rerun()

# ---------------------------------------------------------------------------
# Глоссарий
# ---------------------------------------------------------------------------
with tab_glossary:
    st.subheader("Глоссарий")
    st.caption(
        "Термины подставляются в промпт для выбранной языковой пары и проверяются "
        "эвристикой качества."
    )
    col1, col2, col3 = st.columns([1, 1, 2])
    with col1:
        gl_source = _lang_filter("Исходный язык", "gl_filter_source")
    with col2:
        gl_target = _lang_filter("Целевой язык", "gl_filter_target")
    with col3:
        gl_query = st.text_input("Поиск по термину", key="gl_query")

    data = (
        list_translation_glossary(
            source_lang=gl_source or None,
            target_lang=gl_target or None,
            query=gl_query.strip() or None,
        )
        or {}
    )
    entries = data.get("entries") or []
    st.caption(f"Найдено терминов: {data.get('total', len(entries))}")

    if can_edit_glossary:
        with st.expander("Добавить термин", icon=":material/add:"):
            with st.form("glossary_add"):
                gl_src, gl_tgt = _pair_selectors("gl_add")
                gl_source_term = st.text_input("Термин на исходном языке")
                gl_target_term = st.text_input("Перевод термина")
                gl_note = st.text_input("Примечание", placeholder="необязательно")
                gl_submitted = st.form_submit_button("Добавить термин")
            if gl_submitted:
                if gl_src == gl_tgt:
                    st.warning("Исходный и целевой языки должны различаться.")
                elif not gl_source_term.strip() or not gl_target_term.strip():
                    st.warning("Заполните оба термина.")
                else:
                    result = add_translation_glossary(
                        source_lang=gl_src,
                        target_lang=gl_tgt,
                        source_term=gl_source_term.strip(),
                        target_term=gl_target_term.strip(),
                        note=gl_note.strip() or None,
                    )
                    if result:
                        st.success("Термин добавлен.")
                        st.rerun()
    else:
        st.info("Добавлять и удалять термины могут администратор и редактор.")

    if not entries:
        st.info("Глоссарий пуст.")
    for entry in entries:
        entry_id = entry.get("id", "")
        with st.expander(
            f"{entry.get('source_term', '')} → {entry.get('target_term', '')} · "
            f"{pair_label(entry.get('source_lang', ''), entry.get('target_lang', ''))}"
        ):
            st.write(
                f"**{entry.get('source_term', '')}** → {entry.get('target_term', '')}"
            )
            if entry.get("note"):
                st.caption(entry["note"])
            if can_edit_glossary and st.button(
                "Удалить термин", key=f"gl_delete_{entry_id}", type="tertiary"
            ):
                if delete_translation_glossary(entry_id):
                    st.success("Термин удалён.")
                    st.rerun()

# ---------------------------------------------------------------------------
# HITL
# ---------------------------------------------------------------------------
with tab_hitl:
    st.subheader("Очередь HITL")
    if not can_edit_hitl:
        st.info(
            "Очередь переводов, не прошедших автопроверку, доступна "
            "администратору и редактору."
        )
    else:
        st.caption(
            "Переводы, не прошедшие проверку после всех попыток. "
            "Можно исправить текст, выбрать вариант ансамбля или отменить запись."
        )
        stats = get_translation_hitl_stats() or {}
        col1, col2, col3 = st.columns(3)
        col1.metric("Ожидают", stats.get("pending", 0))
        col2.metric("Подтверждено", stats.get("confirmed", 0))
        col3.metric("Отклонено", stats.get("rejected", 0))

        data = get_translation_hitl(limit=20) or {}
        examples = data.get("examples") or []
        st.caption(f"Показано {len(examples)} из {data.get('total', 0)}")

        if not examples:
            st.info("Очередь пуста.")

        for example in examples:
            example_id = example.get("id", "")
            pair = pair_label(
                example.get("source_lang", ""), example.get("target_lang", "")
            )
            with st.expander(
                f"ID {example_id[:8]}… · {pair} · "
                f"оценка {format_score(example.get('quality_score'))}"
            ):
                st.write(f"**Исходный текст:** {example.get('source_text', '')}")
                st.write(
                    f"**Предложенный перевод:** {example.get('proposed_translation', '')}"
                )
                st.caption(
                    f"Режим: {example.get('mode')} · "
                    f"Модель: {example.get('model_used')} · "
                    f"Попыток: {example.get('attempts', 0)}"
                )
                reasons = example.get("reasons") or []
                if reasons:
                    st.write("**Причины:**")
                    for reason in reasons:
                        st.write(f"- {reason}")

                variants = example.get("variants") or []
                text_key = f"hitl_text_{example_id}"
                if text_key not in st.session_state:
                    st.session_state[text_key] = (
                        example.get("proposed_translation") or ""
                    )

                if variants:
                    st.markdown("**Варианты ансамбля:**")
                    choice = st.selectbox(
                        "Выбрать вариант",
                        list(range(len(variants))),
                        key=f"hitl_choice_{example_id}",
                        format_func=lambda index: (
                            f"{variants[index].get('model', '—')} · "
                            f"{format_score(variants[index].get('quality_score'))} · "
                            f"{short(variants[index].get('translated_text', ''), 80)}"
                        ),
                    )
                    if st.button(
                        "Подставить выбранный вариант",
                        key=f"hitl_use_{example_id}",
                    ):
                        st.session_state[text_key] = (
                            variants[choice].get("translated_text") or ""
                        )
                        st.rerun()

                corrected = st.text_area(
                    "Исправленный перевод",
                    height=160,
                    key=text_key,
                )
                confirm_col, reject_col = st.columns(2)
                with confirm_col:
                    if st.button(
                        "Подтвердить",
                        key=f"hitl_confirm_{example_id}",
                        type="primary",
                        width="stretch",
                    ):
                        if len(corrected.strip()) < 1:
                            st.warning("Перевод не может быть пустым.")
                        else:
                            result = confirm_translation_hitl(
                                example_id, corrected.strip()
                            )
                            if result:
                                st.success(
                                    result.get(
                                        "message", "Перевод подтверждён и сохранён в TM"
                                    )
                                )
                                st.rerun()
                with reject_col:
                    if st.button(
                        "Отменить",
                        key=f"hitl_reject_{example_id}",
                        width="stretch",
                    ):
                        result = reject_translation_hitl(example_id)
                        if result:
                            st.success(result.get("message", "Запись отклонена"))
                            st.rerun()

# ---------------------------------------------------------------------------
# История
# ---------------------------------------------------------------------------
with tab_history:
    st.subheader("История переводов")
    st.caption("История текущего пользователя хранится на сервере.")
    history = get_translation_history(limit=50) or {}
    entries = history.get("entries") or []

    if entries and st.button("Очистить историю", key="translate_history_clear"):
        if clear_translation_history():
            st.success("История очищена.")
            st.rerun()

    if not entries:
        st.info("История переводов пуста.")
    for entry in entries:
        pair = pair_label(entry.get("source_lang", ""), entry.get("target_lang", ""))
        with st.expander(
            f"{short(entry.get('source_text', ''), 70)} · {pair} · "
            f"{str(entry.get('created_at') or '')[:19]}"
        ):
            st.write(f"**Исходник:** {entry.get('source_text', '')}")
            st.write(f"**Перевод:** {entry.get('translated_text', '')}")
            meta = [
                f"режим: {entry.get('mode')}",
                f"модель: {entry.get('model_used')}",
                f"оценка: {format_score(entry.get('quality_score'))}",
            ]
            if entry.get("tm_hit"):
                meta.append("из TM")
            if entry.get("hitl_required"):
                meta.append("в HITL")
            st.caption(" · ".join(meta))

# ---------------------------------------------------------------------------
# Метрики
# ---------------------------------------------------------------------------
with tab_metrics:
    st.subheader("Метрики перевода")
    metrics = get_translation_metrics() or {}
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Всего переводов", metrics.get("total_translations", 0))
    col2.metric("Попаданий в TM", metrics.get("tm_hits", 0))
    col3.metric("Требовали HITL", metrics.get("hitl_required", 0))
    col4.metric("Средняя оценка", format_score(metrics.get("avg_quality")))
    col1, col2, col3 = st.columns(3)
    col1.metric("Записей TM", metrics.get("tm_entries", 0))
    col2.metric("Терминов глоссария", metrics.get("glossary_entries", 0))
    hitl = metrics.get("hitl") or {}
    col3.metric("HITL ожидает", hitl.get("pending", 0))

    pairs = metrics.get("pairs") or []
    if pairs:
        st.markdown("**Языковые пары:**")
        for pair in pairs:
            st.write(
                f"- {pair_label(pair.get('source_lang', ''), pair.get('target_lang', ''))}: "
                f"{pair.get('count', 0)}"
            )
    else:
        st.caption("Метрики появятся после первых переводов.")
