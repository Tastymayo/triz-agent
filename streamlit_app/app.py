# streamlit_app/app.py
"""Точка входа Streamlit: оформление, вход в аккаунт и боковое меню.

Содержимое главной страницы вынесено в ``views/home.py``. Здесь остаются
только конфигурация, аутентификация и сборка навигации: страницы
регистрируются в скрытом ``st.navigation``, а меню рисуется вручную —
так бренд и история стоят выше списка, а блок администратора свёрнут.
"""

from __future__ import annotations

import streamlit as st

from utils.api_client import login, logout, register
from utils.history import ensure_loaded, render_history
from utils.methods import LANGUAGES, TARGET_LANGUAGES
from utils.navigation import (
    HOME_PAGE,
    USER_SECTION,
    build_navigation,
    current_slug,
    render_admin_nav,
    render_user_nav,
)
from utils.theme import apply_theme

st.set_page_config(
    page_title="ТРИЗ-Агент",
    layout="wide",
    initial_sidebar_state="expanded",
)
apply_theme()

for key, default in (
    ("access_token", None),
    ("user", None),
    ("quick_result", None),
    ("quick_key", None),
    ("ui_source_language", "auto"),
    ("ui_target_language", "ru"),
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


BRAND_HTML = (
    '<div class="triz-brand">'
    '<div class="triz-brand-mark">Т</div>'
    "<div>"
    '<div class="triz-brand-name">ТРИЗ-Агент</div>'
    '<div class="triz-brand-sub">поиск изобретательских решений</div>'
    "</div>"
    "</div>"
)

user = st.session_state.get("user")
role = (user or {}).get("role", "user")

if user:
    navigation = build_navigation(role)
else:
    # Без входа доступна только главная с формой логина в сайдбаре.
    navigation = {
        USER_SECTION: [
            st.Page(HOME_PAGE, title="Главная", icon=":material/home:", default=True)
        ]
    }

# Скрытая навигация: регистрирует страницы и выбирает текущую по URL.
page = st.navigation(navigation, position="hidden")

with st.sidebar:
    st.markdown(BRAND_HTML, unsafe_allow_html=True)

    if user:
        with st.expander("Язык перевода", expanded=False, icon=":material/translate:"):
            st.selectbox(
                "Исходный язык",
                list(LANGUAGES.keys()),
                key="ui_source_language",
                format_func=lambda code: LANGUAGES.get(code, code),
            )
            st.selectbox(
                "Целевой язык",
                list(TARGET_LANGUAGES.keys()),
                key="ui_target_language",
                format_func=lambda code: TARGET_LANGUAGES.get(code, code),
            )
            target = {
                "": ("quick_result", "home_result_translate"),
                "solve": ("single_result", "solve_result_translate"),
                "batch": ("batch_result", "batch_result_translate"),
                "ensemble": ("ensemble_result", "ensemble_result_translate"),
            }.get(current_slug())
            result_key, translate_prefix = target or (None, None)
            translate_inflight = bool(
                translate_prefix
                and st.session_state.get(f"{translate_prefix}_translate_inflight")
            )
            translate_clicked = st.button(
                "Перевести",
                key="sidebar_translate",
                icon=":material/translate:",
                type="primary",
                width="stretch",
                disabled=translate_inflight,
            )
            message = st.session_state.pop("sidebar_translate_message", None)
            if message:
                st.caption(message)
            if translate_clicked:
                if result_key and st.session_state.get(result_key):
                    st.session_state["sidebar_translate_requested"] = True
                    st.rerun()
                else:
                    st.session_state["sidebar_translate_message"] = (
                        "Сначала получите решение, затем нажмите «Перевести»."
                    )
                    st.rerun()
            st.caption("Язык результата переводится по кнопке «Перевести».")
        render_user_nav(role)
        ensure_loaded(user)
        render_history()
        render_admin_nav(role)
    else:
        with st.expander("Вход и регистрация", expanded=True):
            login_tab, register_tab = st.tabs(["Вход", "Регистрация"])

            with login_tab:
                with st.form("login_form"):
                    email = st.text_input("Email")
                    password = st.text_input("Пароль", type="password")
                    submitted = st.form_submit_button(
                        "Войти",
                        type="primary",
                        width="stretch",
                    )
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
                        "Создать аккаунт",
                        type="primary",
                        width="stretch",
                    )
                if reg_submitted:
                    error = _validate_password(reg_password)
                    if error:
                        st.error(error)
                    elif register(reg_email, reg_username, reg_password, reg_full_name):
                        st.rerun()

# Профиль и выход — в правом верхнем углу, чтобы не занимать боковое меню.
if user:
    display_name = user.get("username") or user.get("email") or "пользователь"
    role_label = {
        "admin": "администратор",
        "editor": "редактор",
        "user": "пользователь",
    }.get(role, role)

    # Внешний контейнер прижимает «таблетку» профиля к правому краю.
    with st.container(
        key="user-bar",
        horizontal=True,
        horizontal_alignment="right",
        width="stretch",
    ):
        with st.container(
            key="user-corner",
            horizontal=True,
            vertical_alignment="center",
            width="content",
        ):
            st.caption(f"{display_name} · {role_label}")
            if st.button("Выйти", key="logout_top_right", type="tertiary"):
                logout()
                st.rerun()

page.run()
