# streamlit_app/app.py
"""Главная страница ТРИЗ-Агента: вход, dashboard и быстрый запрос."""

from __future__ import annotations

import streamlit as st

from utils.api_client import (
    login,
    logout,
    register,
    solve,
)
from utils.methods import DOMAINS, ENGINES, EVAL_MODES
from utils.render import render_solution

st.set_page_config(
    page_title="ТРИЗ-Агент",
    page_icon="🧩",
    layout="wide",
    initial_sidebar_state="expanded",
)

for key, default in (
    ("access_token", None),
    ("user", None),
    ("quick_result", None),
    ("quick_key", None),
):
    st.session_state.setdefault(key, default)


def _validate_password(password: str) -> str | None:
    if len(password) < 8:
        return "Пароль должен быть не короче 8 символов."
    if not any(ch.isdigit() for ch in password):
        return "Пароль должен содержать цифру."
    if not any(ch.isupper() for ch in password):
        return "Пароль должен содержать заглавную букву."
    if len(password.encode("utf-8")) > 72:
        return "Пароль слишком длинный (максимум 72 байта)."
    return None


with st.sidebar:
    st.title("🧩 ТРИЗ-Агент")
    user = st.session_state.get("user")

    if user:
        st.write(f"**{user.get('username', user.get('email'))}**")
        st.caption(f"роль: {user.get('role', 'user')}")
        if st.button("Выйти", use_container_width=True):
            logout()
            st.rerun()
    else:
        login_tab, register_tab = st.tabs(["Вход", "Регистрация"])

        with login_tab:
            with st.form("login_form"):
                email = st.text_input("Email")
                password = st.text_input("Пароль", type="password")
                submitted = st.form_submit_button("Войти", use_container_width=True)
            if submitted:
                if login(email, password):
                    st.rerun()

        with register_tab:
            with st.form("register_form"):
                reg_email = st.text_input("Email", key="reg_email")
                reg_username = st.text_input("Логин", key="reg_username")
                reg_full_name = st.text_input("Имя", key="reg_full_name")
                reg_password = st.text_input(
                    "Пароль", type="password", key="reg_password"
                )
                reg_submitted = st.form_submit_button(
                    "Создать аккаунт", use_container_width=True
                )
            if reg_submitted:
                error = _validate_password(reg_password)
                if error:
                    st.error(error)
                elif register(reg_email, reg_username, reg_password, reg_full_name):
                    st.rerun()

st.title("ТРИЗ-Агент")
st.caption(
    "Поиск изобретательских решений: гибридный RAG по базе ТРИЗ, "
    "мультиагентная проверка и HITL."
)

if not st.session_state.get("user"):
    st.info("Войдите или создайте аккаунт в боковой панели.")
    st.stop()

role = st.session_state.user.get("role", "user")
is_editor = role in ("admin", "editor")
is_admin = role == "admin"

st.subheader("Быстрый запрос")
with st.form("quick_solve"):
    task_text = st.text_area(
        "Условие задачи",
        placeholder="Например: снизить вибрацию насоса без роста стоимости",
        height=100,
    )
    desired_result = st.text_input("Желаемый результат", placeholder="необязательно")
    col1, col2, col3 = st.columns(3)
    with col1:
        engine = st.selectbox("Движок", ENGINES, index=0)
    with col2:
        eval_mode = st.selectbox("Режим", EVAL_MODES, index=len(EVAL_MODES) - 1)
    with col3:
        domain = st.selectbox("Домен", DOMAINS, index=0)
    project_name = st.text_input("Проект", placeholder="необязательно")
    quick_submitted = st.form_submit_button(
        "Найти решение", type="primary", use_container_width=True
    )

if quick_submitted:
    if len(task_text.strip()) < 3:
        st.warning("Условие задачи должно содержать хотя бы 3 символа.")
    else:
        with st.spinner("Агенты работают… Это может занять до нескольких минут."):
            result = solve(
                task_text,
                desired_result=desired_result,
                engine=engine,
                eval_mode=eval_mode,
                domain=domain,
                project_name=project_name,
            )
        if result:
            st.session_state.quick_result = result
            st.session_state.quick_key = (
                f"{task_text}|{desired_result}|{engine}|{eval_mode}|{domain}"
            )

if st.session_state.get("quick_result"):
    current_key = f"{task_text}|{desired_result}|{engine}|{eval_mode}|{domain}"
    if st.session_state.get("quick_key") == current_key:
        render_solution(st.session_state.quick_result)

st.divider()
st.subheader("Разделы")

pages = [
    ("pages/1_Solve.py", "🧩 Решение задачи", "Полный пайплайн с деталями"),
    ("pages/2_Batch_Solve.py", "📦 Пакет задач", "До 50 задач за раз"),
    ("pages/3_Ensemble.py", "🎛️ Ансамбль моделей", "Несколько LLM, лучший вариант"),
    (
        "pages/4_Multi_Method.py",
        "🧠 Несколько методов",
        "Одна задача разными методами ТРИЗ",
    ),
    ("pages/7_Evaluation.py", "📊 Оценка", "Метрики решений"),
    ("pages/8_System_Health.py", "❤️ Состояние системы", "Сервисы и кэш"),
]
if is_admin:
    pages.append(("pages/5_Knowledge_Base.py", "📚 База знаний", "Термины и кейсы"))
if is_editor:
    pages.append(("pages/6_HITL.py", "👤 HITL", "Очередь экспертной проверки"))

columns = st.columns(2)
for index, (path, label, caption) in enumerate(pages):
    with columns[index % 2]:
        st.page_link(path, label=label)
        st.caption(caption)
