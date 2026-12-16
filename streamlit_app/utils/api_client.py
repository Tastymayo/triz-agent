# streamlit_app/utils/api_client.py
"""Тонкая обёртка над HTTP API ТРИЗ-Агента.

Одна точка правды для заголовков, разбора ошибок FastAPI и сброса
сессии при 401. Страницы UI не работают с ``requests`` напрямую.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import quote

import requests
import streamlit as st

try:
    API_URL = st.secrets.get("API_URL", "http://localhost:8000")
except Exception:  # secrets.toml может отсутствовать
    API_URL = "http://localhost:8000"

_EPHEMERAL_SUFFIXES = ("_result", "_data", "_key", "_pending", "_inflight")


def get_headers() -> Dict[str, str]:
    token = st.session_state.get("access_token")
    if token:
        return {"Authorization": f"Bearer {token}"}
    return {}


def _extract_detail(response: requests.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return (response.text or "")[:500]

    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, str):
        return detail
    if isinstance(detail, list):
        parts = []
        for item in detail:
            if isinstance(item, dict):
                loc = ".".join(str(x) for x in item.get("loc", []))
                msg = item.get("msg", "")
                parts.append(f"{loc}: {msg}" if loc else msg)
            else:
                parts.append(str(item))
        return "; ".join(part for part in parts if part)
    return ""


_FORM_PREFIXES = (
    "home_",
    "single_",
    "batch_",
    "ensemble_",
    "multi_",
    "translate_",
    "tr_",
    "tm_",
    "glossary_",
    "translation_",
)


def api_request(method: str, endpoint: str, **kwargs: Any) -> Optional[Dict[str, Any]]:
    url = f"{API_URL}{endpoint}"
    silent = bool(kwargs.pop("silent", False))
    headers = get_headers()
    if "headers" in kwargs:
        headers.update(kwargs.pop("headers"))
    if "files" not in kwargs:
        headers.setdefault("Content-Type", "application/json")

    try:
        response = requests.request(method, url, headers=headers, timeout=900, **kwargs)

        # /health при сбое сервиса отвечает 503 с диагностическим JSON.
        if endpoint == "/health" and response.status_code == 503:
            try:
                return response.json()
            except ValueError:
                return {}

        response.raise_for_status()
        if not silent:
            st.session_state["last_api_error"] = None
        return response.json() if response.content else {}

    except requests.exceptions.RequestException as exc:
        if silent:
            return None
        status = exc.response.status_code if exc.response is not None else "??"
        detail = _extract_detail(exc.response) if exc.response is not None else ""
        message = f"API Error ({status}): {detail or exc}"
        st.session_state["last_api_error"] = message
        st.error(message)
        if exc.response is not None and exc.response.status_code == 401:
            _clear_session_state()
        return None


def _clear_session_state() -> None:
    st.session_state.access_token = None
    st.session_state.user = None
    st.session_state["last_api_error"] = None
    for key in list(st.session_state.keys()):
        if not isinstance(key, str):
            continue
        if (
            key.endswith(_EPHEMERAL_SUFFIXES)
            or key.startswith("history::")
            or key.startswith("history_loaded::")
            or key.startswith(_FORM_PREFIXES)
        ):
            del st.session_state[key]


def login(email: str, password: str) -> bool:
    result = api_request(
        "POST",
        "/auth/login",
        json={"email": email, "password": password},
    )
    if result and "access_token" in result:
        st.session_state.access_token = result["access_token"]
        st.session_state.user = result
        return True
    return False


def register(email: str, username: str, password: str, full_name: str = "") -> bool:
    result = api_request(
        "POST",
        "/auth/register",
        json={
            "email": email,
            "username": username,
            "password": password,
            "full_name": full_name,
        },
    )
    if result and "access_token" in result:
        st.session_state.access_token = result["access_token"]
        st.session_state.user = result
        return True
    return False


def logout() -> None:
    _clear_session_state()


def get_me() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/auth/me")


def get_methods() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/methods")


def get_health() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/health")


# ---------------------------------------------------------------------------
# Решение задач
# ---------------------------------------------------------------------------
def get_history(limit: int = 20) -> Optional[Dict[str, Any]]:
    """История запросов и ответов текущего пользователя (без всплывающих ошибок)."""

    return api_request("GET", "/history", params={"limit": limit}, silent=True)


def clear_history() -> Optional[Dict[str, Any]]:
    return api_request("DELETE", "/history", silent=True)


def solve(
    task_text: str,
    desired_result: str = "",
    engine: str = "auto",
    eval_mode: str = "full",
    domain: str = "general",
    project_name: str = "",
    strict_engine: bool = False,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/solve",
        json={
            "task_text": task_text,
            "desired_result": desired_result,
            "engine": engine,
            "eval_mode": eval_mode,
            "domain": domain,
            "project_name": project_name,
            "strict_engine": strict_engine,
        },
    )


def solve_multi(
    task_text: str,
    methods: List[str],
    desired_result: str = "",
    engine: str = "auto",
    domain: str = "general",
    project_name: str = "",
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/solve/multi",
        json={
            "task_text": task_text,
            "desired_result": desired_result,
            "methods": methods,
            "engine": engine,
            "domain": domain,
            "project_name": project_name,
        },
    )


def solve_batch(
    tasks: List[str],
    desired_result: str = "",
    engine: str = "auto",
    eval_mode: str = "full",
    domain: str = "general",
    project_name: str = "",
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/solve/batch",
        json={
            "tasks": tasks,
            "desired_result": desired_result,
            "engine": engine,
            "eval_mode": eval_mode,
            "domain": domain,
            "project_name": project_name,
        },
    )


def solve_ensemble(
    task_text: str,
    models: List[str],
    desired_result: str = "",
    domain: str = "general",
    project_name: str = "",
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/solve/ensemble",
        json={
            "task_text": task_text,
            "desired_result": desired_result,
            "models": models,
            "domain": domain,
            "project_name": project_name,
        },
    )


# ---------------------------------------------------------------------------
# Перевод
# ---------------------------------------------------------------------------
def get_translation_options() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/translate/options", silent=True)


def translate(
    text: str,
    source_lang: str = "auto",
    target_lang: str = "ru",
    mode: str = "hybrid",
    model: Optional[str] = None,
    use_tm: bool = True,
    use_glossary: bool = True,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/translate",
        json={
            "text": text,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "mode": mode,
            "model": model,
            "use_tm": use_tm,
            "use_glossary": use_glossary,
        },
    )


def translate_batch(
    texts: List[str],
    source_lang: str = "auto",
    target_lang: str = "ru",
    mode: str = "hybrid",
    model: Optional[str] = None,
    use_tm: bool = True,
    use_glossary: bool = True,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/translate/batch",
        json={
            "texts": texts,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "mode": mode,
            "model": model,
            "use_tm": use_tm,
            "use_glossary": use_glossary,
        },
    )


def translate_ensemble(
    text: str,
    models: List[str],
    source_lang: str = "auto",
    target_lang: str = "ru",
    mode: str = "full",
    use_tm: bool = True,
    use_glossary: bool = True,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/translate/ensemble",
        json={
            "text": text,
            "models": models,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "mode": mode,
            "use_tm": use_tm,
            "use_glossary": use_glossary,
        },
    )


def get_translation_history(limit: int = 20) -> Optional[Dict[str, Any]]:
    return api_request(
        "GET", "/translate/history", params={"limit": limit}, silent=True
    )


def clear_translation_history() -> Optional[Dict[str, Any]]:
    return api_request("DELETE", "/translate/history", silent=True)


def list_translation_memory(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if source_lang:
        params["source_lang"] = source_lang
    if target_lang:
        params["target_lang"] = target_lang
    if query:
        params["query"] = query
    return api_request("GET", "/translate/memory", params=params, silent=True)


def add_translation_memory(
    source_lang: str,
    target_lang: str,
    source_text: str,
    target_text: str,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/translate/memory",
        json={
            "source_lang": source_lang,
            "target_lang": target_lang,
            "source_text": source_text,
            "target_text": target_text,
        },
    )


def delete_translation_memory(entry_id: str) -> Optional[Dict[str, Any]]:
    return api_request("DELETE", f"/translate/memory/{quote(entry_id, safe='')}")


def list_translation_glossary(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    query: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if source_lang:
        params["source_lang"] = source_lang
    if target_lang:
        params["target_lang"] = target_lang
    if query:
        params["query"] = query
    return api_request("GET", "/translate/glossary", params=params, silent=True)


def add_translation_glossary(
    source_lang: str,
    target_lang: str,
    source_term: str,
    target_term: str,
    note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/translate/glossary",
        json={
            "source_lang": source_lang,
            "target_lang": target_lang,
            "source_term": source_term,
            "target_term": target_term,
            "note": note,
        },
    )


def delete_translation_glossary(entry_id: str) -> Optional[Dict[str, Any]]:
    return api_request("DELETE", f"/translate/glossary/{quote(entry_id, safe='')}")


def get_translation_hitl(
    limit: int = 10,
    offset: int = 0,
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if source_lang:
        params["source_lang"] = source_lang
    if target_lang:
        params["target_lang"] = target_lang
    return api_request("GET", "/translate/hitl", params=params, silent=True)


def get_translation_hitl_stats() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/translate/hitl/stats", silent=True)


def confirm_translation_hitl(
    entry_id: str, corrected_translation: str
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        f"/translate/hitl/{quote(entry_id, safe='')}/confirm",
        json={"corrected_translation": corrected_translation},
    )


def reject_translation_hitl(entry_id: str) -> Optional[Dict[str, Any]]:
    return api_request("POST", f"/translate/hitl/{quote(entry_id, safe='')}/reject")


def get_translation_metrics() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/translate/metrics", silent=True)


# ---------------------------------------------------------------------------
# База знаний (admin)
# ---------------------------------------------------------------------------
def add_term(
    term: str,
    definition: str,
    category: str = "general",
    source: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/admin/terms/add",
        json={
            "term": term,
            "definition": definition,
            "category": category,
            "source": source,
        },
    )


def list_terms(
    category: Optional[str] = None, limit: int = 100, offset: int = 0
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if category:
        params["category"] = category
    return api_request("GET", "/admin/terms/list", params=params)


def delete_term(entry_id: str) -> Optional[Dict[str, Any]]:
    return api_request("DELETE", f"/admin/terms/{quote(entry_id, safe='')}")


def import_terms_csv(file) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/admin/terms/import-csv",
        files={"file": (file.name, file.getvalue(), "text/csv")},
    )


def add_case(
    title: str,
    problem_text: str,
    solution_text: str,
    methods: List[str],
    industry: str = "general",
    source: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/admin/cases/add",
        json={
            "title": title,
            "problem_text": problem_text,
            "solution_text": solution_text,
            "methods": methods,
            "industry": industry,
            "source": source,
        },
    )


def list_cases(
    industry: Optional[str] = None, limit: int = 100, offset: int = 0
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if industry:
        params["industry"] = industry
    return api_request("GET", "/admin/cases/list", params=params)


def delete_case(entry_id: str) -> Optional[Dict[str, Any]]:
    return api_request("DELETE", f"/admin/cases/{quote(entry_id, safe='')}")


def import_cases_csv(file) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/admin/cases/import-csv",
        files={"file": (file.name, file.getvalue(), "text/csv")},
    )


# ---------------------------------------------------------------------------
# Кэш
# ---------------------------------------------------------------------------
def clear_cache(
    eval_mode: Optional[str] = None, task_text: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {}
    if eval_mode:
        params["eval_mode"] = eval_mode
    if task_text:
        params["task_text"] = task_text
    return api_request("DELETE", "/admin/cache/clear", params=params)


def get_cache_stats() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/admin/cache/stats")


# ---------------------------------------------------------------------------
# HITL
# ---------------------------------------------------------------------------
def save_correction(
    task_text: str,
    corrected_solution: str,
    desired_result: str = "",
    methods: Optional[List[str]] = None,
    industry: str = "general",
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/hitl/save-correction",
        json={
            "task_text": task_text,
            "corrected_solution": corrected_solution,
            "desired_result": desired_result,
            "methods": methods or [],
            "industry": industry,
        },
    )


def get_uncertain(
    project_name: Optional[str] = None,
    limit: int = 10,
    offset: int = 0,
) -> Optional[Dict[str, Any]]:
    params: Dict[str, Any] = {"limit": limit, "offset": offset}
    if project_name:
        params["project_name"] = project_name
    return api_request("GET", "/hitl/uncertain", params=params)


def confirm_uncertain(
    example_id: str,
    corrected_solution: str,
    industry: str = "general",
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        f"/hitl/uncertain/{quote(example_id, safe='')}/confirm",
        json={
            "corrected_solution": corrected_solution,
            "industry": industry,
        },
    )


def reject_uncertain(example_id: str) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        f"/hitl/uncertain/{quote(example_id, safe='')}/reject",
    )


def get_uncertain_stats() -> Optional[Dict[str, Any]]:
    return api_request("GET", "/hitl/uncertain/stats")


# ---------------------------------------------------------------------------
# Оценка
# ---------------------------------------------------------------------------
def run_evaluation(
    hypotheses: List[str],
    references: Optional[List[str]] = None,
    methods: Optional[List[List[str]]] = None,
) -> Optional[Dict[str, Any]]:
    return api_request(
        "POST",
        "/eval/run",
        json={
            "hypotheses": hypotheses,
            "references": references,
            "methods": methods,
        },
    )
