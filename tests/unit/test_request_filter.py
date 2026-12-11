# tests/unit/test_request_filter.py
"""L0-фильтр запросов: отсечение неподходящих задач и объяснение причины."""

import pytest

from backend.services.request_filter import assess_request

ACCEPTED_TASKS = [
    "Снизить вибрацию насоса без роста стоимости",
    "Уменьшить массу кронштейна без потери прочности",
    "Устранить перегрев блока без вентилятора",
    "Reduce pump vibration without increasing cost",
    "Снизить температуру с 80 до 60 градусов",
    "Оптимизировать алгоритм сортировки",
]

REJECTED_TASKS = [
    ("напиши калькулятор на питоне", "code"),
    ("Напиши программу для сортировки", "code"),
    ("def foo(): return 1", "code"),
    ("SELECT * FROM users WHERE id = 1", "code"),
    ("реши уравнение 2x+3=7", "math"),
    ("Сколько будет 2+2?", "math"),
    ("привет", "chit_chat"),
    ("Расскажи анекдот", "chit_chat"),
    ("напиши стих про осень", "creative"),
    ("переведи текст на английский", "translation"),
    ("сделай лучше", "vague"),
    ("фывапролдж", "gibberish"),
    ("asdfghjkl", "gibberish"),
    ("аааааааа", "gibberish"),
    ("abc", "too_short"),
]


@pytest.mark.parametrize("task_text", ACCEPTED_TASKS)
def test_normal_triz_task_is_accepted(task_text):
    assessment = assess_request(task_text)

    assert assessment.accepted is True
    assert assessment.category == "accepted"
    assert assessment.reason == ""


@pytest.mark.parametrize("task_text,category", REJECTED_TASKS)
def test_obvious_off_topic_task_is_rejected(task_text, category):
    assessment = assess_request(task_text)

    assert assessment.accepted is False
    assert assessment.category == category
    assert assessment.reason
    assert assessment.suggestion


def test_rejection_explains_reason_and_suggestion():
    assessment = assess_request("напиши калькулятор на питоне")

    assert assessment.category == "code"
    assert "код" in assessment.reason
    assert "инженерную задачу" in assessment.suggestion
    assert assessment.to_context() == {
        "category": "code",
        "reason": assessment.reason,
        "suggestion": assessment.suggestion,
    }
