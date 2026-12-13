# streamlit_app/utils/render.py
"""Общие блоки отображения для страниц Streamlit."""

from __future__ import annotations

from html import escape

import streamlit as st

from utils.helpers import format_score, short
from utils.methods import TRIZ_METHODS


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
    with st.expander(f"Рассуждения агентов ({len(log)} шагов)"):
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
    render_knowledge_refs("Использованные термины", details.get("terms_used") or [])
    render_knowledge_refs("Использованные кейсы", details.get("cases_used") or [])
    render_reasoning(details.get("reasoning_log"))


def render_solution(result: dict) -> None:
    """Компактный блок решения (используется старыми страницами)."""

    st.success(result.get("solution") or "(пустое решение)")
    meta = [
        f"engine: {result.get('engine_used')}",
        f"model: {result.get('model_used')}",
        f"mode: {result.get('eval_mode')}",
        f"critic: {format_score(result.get('critic_score'))}",
        f"cached: {result.get('cached')}",
    ]
    st.caption(" · ".join(meta))
    with st.expander("Детали решения"):
        render_details(result)


# ---------------------------------------------------------------------------
# Вкладки результата: решение, источники, проверка агентов, оценка
# ---------------------------------------------------------------------------
def _score(value) -> str:
    return "—" if value is None else f"{float(value):.2f}"


def _chips(items: list[str], titles: dict[str, str] | None = None) -> None:
    if not items:
        return
    titles = titles or {}
    html = "".join(
        f'<span class="triz-chip">{escape(titles.get(item, item))}</span>'
        for item in items
    )
    st.markdown(html, unsafe_allow_html=True)


def render_ref_cards(title: str, refs: list[dict]) -> None:
    """Источники RAG карточками: без вложенных раскрывающихся блоков."""

    st.markdown(f"**{title}** · {len(refs)}")
    if not refs:
        st.caption("Ничего не найдено.")
        return

    for ref in refs:
        meta = []
        if ref.get("industry"):
            meta.append(f"отрасль: {ref['industry']}")
        if ref.get("methods"):
            meta.append(f"методы: {ref['methods']}")
        if ref.get("score") is not None:
            meta.append(f"релевантность: {float(ref['score']):.3f}")
        meta_html = (
            f'<div class="triz-ref-meta">{escape(" · ".join(meta))}</div>'
            if meta
            else ""
        )
        solution_html = ""
        if ref.get("solution"):
            solution_html = (
                '<div class="triz-ref-meta">Решение: '
                f"{escape(short(ref['solution'], 300))}</div>"
            )

        st.markdown(
            '<div class="triz-ref">'
            f'<div class="triz-ref-title">{escape(str(ref.get("title", "")))}</div>'
            f'<div class="triz-ref-text">{escape(str(ref.get("text", "")))}</div>'
            f"{solution_html}{meta_html}"
            "</div>",
            unsafe_allow_html=True,
        )


def render_result_tabs(result: dict) -> None:
    """Результат /solve во вкладках, чтобы не скроллить длинную страницу."""

    solution_tab, sources_tab, agents_tab, evaluation_tab = st.tabs(
        ["Решение", "Источники", "Проверка агентов", "Оценка"]
    )

    with solution_tab:
        with st.container(key="solution-card"):
            st.markdown(result.get("solution") or "_Пустое решение._")
        meta = [
            f"движок: {result.get('engine_used') or '—'}",
            f"модель: {result.get('model_used') or '—'}",
            f"режим: {result.get('eval_mode') or '—'}",
            f"из кэша: {'да' if result.get('cached') else 'нет'}",
        ]
        st.caption(" · ".join(meta))
        if result.get("desired_result"):
            st.caption(f"Желаемый результат: {result['desired_result']}")

    with sources_tab:
        methods = result.get("recommended_methods") or []
        if methods:
            st.markdown("**Методы ТРИЗ**")
            _chips(methods, TRIZ_METHODS)
        render_ref_cards("Термины из базы знаний", result.get("terms_used") or [])
        render_ref_cards("Похожие кейсы", result.get("cases_used") or [])
        if not methods and not result.get("terms_used") and not result.get("cases_used"):
            st.caption(
                "RAG-контекст пуст: база знаний не дала совпадений, "
                "решение построено только на модели."
            )

    with agents_tab:
        validation = result.get("validation_passed")
        if validation is None:
            validation_text = "—"
        else:
            validation_text = "пройдена" if validation else "не пройдена"

        editor = result.get("editor_changed")
        if editor is None:
            editor_text = "—"
        else:
            editor_text = "правил" if editor else "без правок"

        def _metrics(items: list[tuple[str, str]]) -> None:
            for start in range(0, len(items), 2):
                columns = st.columns(2)
                for column, (label, value) in zip(columns, items[start : start + 2]):
                    with column:
                        st.metric(label, value)

        _metrics(
            [
                ("Валидация", validation_text),
                ("Оценка критика", _score(result.get("critic_score"))),
                ("Итерации", str(result.get("iterations") or 0)),
                ("Редактор", editor_text),
            ]
        )

        if result.get("critic_reasoning"):
            st.markdown("**Комментарий критика**")
            st.write(result["critic_reasoning"])

        suggestions = result.get("critic_suggestions") or []
        if suggestions:
            st.markdown("**Замечания**")
            for suggestion in suggestions:
                st.write(f"- {suggestion}")

        missing = result.get("critic_missing_methods") or []
        if missing:
            st.markdown("**Не хватило методов**")
            _chips(missing, TRIZ_METHODS)

        render_reasoning(result.get("reasoning_log"))

    with evaluation_tab:
        def _metrics(items: list[tuple[str, str]]) -> None:
            for start in range(0, len(items), 2):
                columns = st.columns(2)
                for column, (label, value) in zip(columns, items[start : start + 2]):
                    with column:
                        st.metric(label, value)

        _metrics(
            [
                ("Релевантность", _score(result.get("critic_relevance"))),
                ("Осуществимость", _score(result.get("critic_feasibility"))),
                ("Опора на ТРИЗ", _score(result.get("critic_triz_grounding"))),
                ("Ясность", _score(result.get("critic_clarity"))),
            ]
        )

        st.caption(
            f"Итоговая оценка: {_score(result.get('critic_score'))} из 10 · "
            f"итераций: {result.get('iterations') or 0} · "
            f"валидация: "
            + (
                "—"
                if result.get("validation_passed") is None
                else ("пройдена" if result.get("validation_passed") else "не пройдена")
            )
        )
