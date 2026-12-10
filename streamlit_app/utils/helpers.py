# streamlit_app/utils/helpers.py
"""Мелкие утилиты UI."""


def entry_id(entry: dict) -> str:
    """Идентификатор записи базы знаний."""
    if entry.get("id"):
        return entry["id"]
    return f"{entry.get('kind', 'case')}|{entry.get('title', '')}"


def filter_value(label: str):
    """Сентинел «All» → ``None`` для API."""
    return None if label in (None, "", "All", "Все") else label


def short(text: str, n: int = 60) -> str:
    text = (text or "").strip()
    return text if len(text) <= n else text[:n] + "..."


def format_score(score) -> str:
    return "N/A" if score is None else f"{float(score):.2f}"


def parse_lines(raw: str) -> list[str]:
    return [line.strip() for line in (raw or "").splitlines() if line.strip()]
