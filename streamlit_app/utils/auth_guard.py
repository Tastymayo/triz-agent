# streamlit_app/utils/auth_guard.py
"""Защита страниц Streamlit: логин и роли."""

import streamlit as st


def current_user() -> dict:
    return st.session_state.get("user") or {}


def require_login() -> dict:
    user = current_user()
    if not user:
        st.error("🔒 Войдите, чтобы открыть эту страницу.")
        st.page_link("app.py", label="→ На главную", icon="🚀")
        st.stop()
    return user


def require_role(*allowed_roles: str) -> dict:
    user = require_login()
    role = user.get("role", "user")
    if role not in allowed_roles:
        st.error("🔒 Нужна роль: " + ", ".join(allowed_roles) + ".")
        st.page_link("app.py", label="→ На главную", icon="🚀")
        st.stop()
    return user
