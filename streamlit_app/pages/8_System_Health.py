# streamlit_app/pages/8_System_Health.py
"""Состояние сервисов, каталог методов и управление кэшем."""

from __future__ import annotations

import streamlit as st

from utils.api_client import clear_cache, get_cache_stats, get_health
from utils.auth_guard import require_role
from utils.methods import EVAL_MODES, TRIZ_METHODS

st.set_page_config(
    page_title="Состояние системы · ТРИЗ-Агент", page_icon="❤️", layout="wide"
)
require_role("admin")

st.title("❤️ Состояние системы")

health = get_health() or {}
status = health.get("status", "unknown")
if status == "healthy":
    st.success("Все сервисы доступны")
else:
    st.error(f"Статус: {status}")

services = health.get("services") or {}
if services:
    columns = st.columns(len(services))
    for column, (name, info) in zip(columns, services.items()):
        info = info or {}
        healthy = bool(info.get("healthy"))
        column.metric(
            name,
            "healthy" if healthy else "unhealthy",
            delta=None,
        )
        if info.get("error"):
            column.caption(str(info["error"])[:200])

col1, col2 = st.columns(2)
col1.metric("Модель по умолчанию", health.get("model", "—"))
col2.metric("Моделей в ансамбле", len(health.get("ensemble_models") or []))

st.divider()
st.subheader("Методы ТРИЗ")
known = health.get("known_methods") or list(TRIZ_METHODS.keys())
st.dataframe(
    [{"Ключ": key, "Название": TRIZ_METHODS.get(key, key)} for key in known],
    use_container_width=True,
    hide_index=True,
)

st.divider()
st.subheader("Кэш решений")
stats = get_cache_stats() or {}
col1, col2 = st.columns(2)
col1.metric("Записей", stats.get("total_entries", 0))
col2.metric("Попаданий", stats.get("total_hits", 0))

st.caption("Очистка кэша необратима. Пустые фильтры означают «все».")
col1, col2 = st.columns(2)
with col1:
    eval_mode = st.selectbox("Режим", ["Все"] + EVAL_MODES)
with col2:
    task_text = st.text_input("Текст задачи (точное совпадение)")

if eval_mode == "Все" and not task_text.strip():
    st.warning("Будет удалён весь кэш решений.")
confirm = st.checkbox("Понимаю, что действие необратимо", key="clear_cache_confirm")
if st.button("Очистить кэш", disabled=not confirm, type="primary"):
    result = clear_cache(
        eval_mode=None if eval_mode == "Все" else eval_mode,
        task_text=task_text.strip() or None,
    )
    if result:
        st.success(f"Удалено записей: {result.get('deleted', 0)}")
