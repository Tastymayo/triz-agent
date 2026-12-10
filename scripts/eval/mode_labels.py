# scripts/eval/mode_labels.py
"""Единый реестр ablation-режимов для eval-скриптов.

Ключи совпадают с ``backend.services.pipeline._MODE_CONFIG``.
"""

MODE_ORDER = ["baseline", "methods", "rag", "full"]

MODE_LABELS = {
    "baseline": "Baseline (только LLM)",
    "methods": "Methods (+ методы и термины)",
    "rag": "RAG (+ гибридный поиск)",
    "full": "Full (+ критик и редактор)",
}


def ordered_modes(modes=None):
    """Возвращает режимы в каноническом порядке."""

    if not modes:
        return list(MODE_ORDER)
    unknown = [mode for mode in modes if mode not in MODE_ORDER]
    if unknown:
        raise ValueError(f"Unknown modes: {unknown}; supported: {MODE_ORDER}")
    return [mode for mode in MODE_ORDER if mode in modes]
