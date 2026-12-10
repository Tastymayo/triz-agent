# streamlit_app/utils/render.py
"""Общие блоки отображения для страниц Streamlit."""

from __future__ import annotations

import streamlit as st

from utils.helpers import format_score, short


def render_knowledge_refs(title: str, refs: list[dict]) -> None:
    if not refs:
        return
    with st.expander(f"{title} ({len(refs)})"):
        for ref in refs:
            st.markdown(f"**{ref.get('title', '')}**")
            st.write(ref.get("text", ""))
            if ref.get("solution"):
                st.caption("Решение: " + short(ref["solution"], 300))
            meta = []
            if ref.get("industry"):
                meta.append(f"отрасль: {ref['industry']}")
            if ref.get("methods"):
                meta.append(f"методы: {ref['methods']}")
            if ref.get("score") is not None:
                meta.append(f"score: {ref['score']:.3f}")
            if meta:
                st.caption(" · ".join(meta))
            st.divider()


def render_reasoning(log: list[dict] | None) -> None:
    if not log:
        return
    with st.expander(f"🧠 Рассуждения агентов ({len(log)} шагов)"):
        for step in log:
            st.markdown(f"**{step.get('agent', step.get('step', 'step'))}**")
            for key, value in step.items():
                if key in ("agent", "step"):
                    continue
                if value in (None, [], {}, ""):
                    continue
                st.write(f"- **{key}:** {value}")
            st.divider()


def render_details(details: dict) -> None:
    methods = details.get("recommended_methods") or []
    if methods:
        st.write("**Методы:** " + ", ".join(methods))
    st.write(
        "**Валидация:** "
        + ("пройдена" if details.get("validation_passed") else "не пройдена")
        + " · **Critic:** "
        + format_score(details.get("critic_score"))
    )
    if details.get("critic_reasoning"):
        st.caption(details["critic_reasoning"])
    if details.get("critic_suggestions"):
        st.write("**Замечания критика:**")
        for suggestion in details["critic_suggestions"]:
            st.write(f"- {suggestion}")
    render_knowledge_refs("📚 Использованные термины", details.get("terms_used") or [])
    render_knowledge_refs("🧩 Использованные кейсы", details.get("cases_used") or [])
    render_reasoning(details.get("reasoning_log"))


def render_solution(result: dict) -> None:
    st.success(result.get("solution") or "(пустое решение)")
    meta = [
        f"engine: {result.get('engine_used')}",
        f"model: {result.get('model_used')}",
        f"mode: {result.get('eval_mode')}",
        f"critic: {format_score(result.get('critic_score'))}",
        f"cached: {result.get('cached')}",
    ]
    st.caption(" · ".join(meta))
    with st.expander("📋 Детали решения"):
        render_details(result)
