# streamlit_app/app.py
"""Точка входа Streamlit: вход в аккаунт и русское боковое меню.

Содержимое главной страницы вынесено в ``views/home.py``. Здесь остаются
только конфигурация, аутентификация и сборка навигации через
``st.navigation``.
"""

from __future__ import annotations

import streamlit as st

from utils.api_client import login, logout, register
from utils.navigation import HOME_PAGE, USER_SECTION, build_navigation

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

user = st.session_state.get("user")
role = (user or {}).get("role", "user")

if user:
    navigation = build_navigation(role)
else:
    # Без входа доступна только главная с формой логина в сайдбаре.
    navigation = {
        USER_SECTION: [
            st.Page(HOME_PAGE, title="Главная", icon="🏠", default=True),
        ]
    }

page = st.navigation(navigation, expanded=True)
page.run()
