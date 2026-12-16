# tests/unit/test_translation.py
"""Пайплайн перевода: оценка качества, TM, глоссарий, HITL, ансамбль."""

import asyncio

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from backend.db.models import Base
from backend.services import translation as service


@pytest.fixture
def factory(tmp_path):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'translation.db'}",
        poolclass=NullPool,
    )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def _create():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    asyncio.run(_create())
    try:
        yield session_factory
    finally:
        asyncio.run(engine.dispose())


def _run(coro):
    return asyncio.run(coro)


class TestEvaluate:
    def test_good_translation_passes(self):
        score, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "Насос шумит", "en", "ru"
        )
        assert passed is True
        assert score == 1.0
        assert reasons == []

    def test_same_as_source_fails(self):
        score, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "The pump is noisy", "en", "ru"
        )
        assert passed is False
        assert "перевод совпадает с исходным текстом" in reasons

    def test_wrong_script_fails(self):
        _, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "The pump is noisy pump", "en", "ru"
        )
        assert passed is False
        assert "текст не на целевом языке" in reasons

    def test_empty_fails(self):
        score, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "   ", "en", "ru"
        )
        assert (score, passed, reasons) == (0.0, False, ["пустой перевод"])

    def test_glossary_compliance(self):
        glossary = [("pump", "насос")]
        _, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "Насос шумит", "en", "ru", glossary=glossary
        )
        assert passed is True
        assert reasons == []

        _, passed, reasons = service.evaluate_translation(
            "The pump is noisy", "Агрегат шумит", "en", "ru", glossary=glossary
        )
        assert passed is False
        assert any("глоссария" in reason for reason in reasons)

    def test_artifact_penalty(self):
        score, passed, _ = service.evaluate_translation(
            "Hello world",
            "Вот перевод: Привет мир, как хорошо что всё получилось",
            "en",
            "ru",
        )
        assert score < 1.0
        assert passed is False


class TestPromptAndLanguage:
    def test_detect_language(self):
        assert service.detect_language("Привет мир") == "ru"
        assert service.detect_language("Hello world") == "en"
        assert service.detect_language("こんにちは世界") == "ja"
        assert service.detect_language("你好世界") == "zh"

    def test_prompt_contains_glossary_and_feedback(self):
        prompt = service.build_translation_prompt(
            "The pump is noisy",
            "en",
            "ru",
            glossary=[{"source_term": "pump", "target_term": "насос", "note": ""}],
            feedback=["перевод слишком короткий"],
        )
        assert "Английский" in prompt
        assert "Русский" in prompt
        assert "pump → насос" in prompt
        assert "перевод слишком короткий" in prompt
        assert "верни только перевод" in prompt


class TestTmAndGlossary:
    def test_glossary_roundtrip(self, factory):
        async def _scenario():
            async with factory() as session:
                await service.add_glossary_entry(
                    session, "en", "ru", "pump", "насос", note="техника"
                )
                entries = await service.get_glossary_entries(
                    session, "en", "ru", text="The pump works"
                )
                assert entries == [
                    {"source_term": "pump", "target_term": "насос", "note": "техника"}
                ]
                unrelated = await service.get_glossary_entries(
                    session, "en", "ru", text="The valve works"
                )
                assert unrelated == []
                listed = await service.list_glossary_entries(session, source_lang="en")
                assert listed["total"] == 1
                entry_id = listed["entries"][0]["id"]
                assert await service.delete_glossary_entry(session, entry_id) is True
                assert (await service.list_glossary_entries(session))["total"] == 0

        _run(_scenario())

    def test_tm_roundtrip(self, factory):
        async def _scenario():
            async with factory() as session:
                entry = await service.store_tm_entry(
                    session,
                    source_text="Hello",
                    target_text="Привет",
                    source_lang="en",
                    target_lang="ru",
                    quality=0.95,
                )
                hit = await service.get_tm_entry(session, "  hello ", "en", "ru")
                assert hit is not None
                assert hit.id == entry.id
                assert hit.hits == 1
                listed = await service.list_tm_entries(session, query="привет")
                assert listed["total"] == 1
                assert await service.delete_tm_entry(session, entry.id) is True
                assert await service.get_tm_entry(session, "Hello", "en", "ru") is None

        _run(_scenario())


class TestPerformTranslation:
    def test_translation_stores_tm_and_uses_cache(self, factory, monkeypatch):
        calls = []

        async def fake_generate(prompt, model_name, temperature=0.2):
            calls.append((model_name, prompt))
            return "Насос шумит"

        monkeypatch.setattr(service, "_generate_translation", fake_generate)

        async def _scenario():
            async with factory() as session:
                first = await service.perform_translation(
                    session,
                    text="The pump is noisy",
                    source_lang="auto",
                    target_lang="ru",
                    mode="hybrid",
                    model="test-model",
                )
                assert first["passed"] is True
                assert first["tm_hit"] is False
                assert first["detected_source_lang"] == "en"
                assert first["translated_text"] == "Насос шумит"
                assert len(calls) == 1

                second = await service.perform_translation(
                    session,
                    text="The pump is noisy",
                    source_lang="auto",
                    target_lang="ru",
                    mode="hybrid",
                    model="test-model",
                )
                assert second["tm_hit"] is True
                assert second["translated_text"] == "Насос шумит"
                assert second["attempts"] == 0
                assert len(calls) == 1

        _run(_scenario())

    def test_hitl_after_repeated_failures_and_confirm(self, factory, monkeypatch):
        calls = []

        async def bad_generate(prompt, model_name, temperature=0.2):
            calls.append(1)
            return "The pump is noisy"

        monkeypatch.setattr(service, "_generate_translation", bad_generate)

        async def _scenario():
            async with factory() as session:
                result = await service.perform_translation(
                    session,
                    text="The pump is noisy",
                    source_lang="en",
                    target_lang="ru",
                    mode="full",
                    model="test-model",
                )
                assert result["passed"] is False
                assert result["attempts"] == 3
                assert len(calls) == 3
                assert result["hitl_required"] is True
                assert result["hitl_id"]

                pending = await service.list_uncertain(session)
                assert pending["total"] == 1
                assert pending["examples"][0]["id"] == result["hitl_id"]

                ok = await service.confirm_uncertain(
                    session, result["hitl_id"], "Насос шумит"
                )
                assert ok is True
                stats = await service.uncertain_stats(session)
                assert stats == {"pending": 0, "confirmed": 1, "rejected": 0}
                tm = await service.get_tm_entry(
                    session, "The pump is noisy", "en", "ru", count_hit=False
                )
                assert tm is not None
                assert tm.target_text == "Насос шумит"

                # Повторный перевод теперь берётся из TM.
                again = await service.perform_translation(
                    session,
                    text="The pump is noisy",
                    source_lang="en",
                    target_lang="ru",
                    mode="hybrid",
                )
                assert again["tm_hit"] is True

        _run(_scenario())

    def test_reject_uncertain(self, factory):
        async def _scenario():
            async with factory() as session:
                hitl_id = await service.queue_uncertain(
                    session,
                    source_text="Hello world",
                    source_lang="en",
                    target_lang="ru",
                    proposed_translation="Hello world",
                    mode="full",
                    model_used="m",
                    attempts=3,
                    quality_score=0.2,
                    reasons=["перевод совпадает с исходным текстом"],
                )
                assert await service.reject_uncertain(session, hitl_id) is True
                assert await service.reject_uncertain(session, hitl_id) is False
                assert (await service.uncertain_stats(session))["rejected"] == 1

        _run(_scenario())

    def test_batch_translation(self, factory, monkeypatch):
        async def fake_generate(prompt, model_name, temperature=0.2):
            return "Насос шумит"

        monkeypatch.setattr(service, "_generate_translation", fake_generate)

        async def _scenario():
            async with factory() as session:
                result = await service.perform_translation_batch(
                    session,
                    texts=["The pump is noisy", "The pump is noisy"],
                    source_lang="en",
                    target_lang="ru",
                    mode="hybrid",
                )
                assert result["total"] == 2
                assert result["passed"] == 2
                assert result["tm_hits"] == 1

        _run(_scenario())

    def test_ensemble_picks_best_and_queues_hitl(self, factory, monkeypatch):
        async def fake_generate(prompt, model_name, temperature=0.2):
            if model_name == "good":
                return "Насос шумит"
            return "The pump is noisy"

        monkeypatch.setattr(service, "_generate_translation", fake_generate)

        async def _scenario():
            async with factory() as session:
                result = await service.perform_translation_ensemble(
                    session,
                    text="The pump is noisy",
                    models=["good", "bad"],
                    source_lang="en",
                    target_lang="ru",
                    mode="full",
                )
                assert result["passed"] is True
                assert result["model_used"] == "good"
                assert result["translated_text"] == "Насос шумит"
                assert len(result["variants"]) == 2

                async def all_bad(prompt, model_name, temperature=0.2):
                    return "The pump is noisy"

                monkeypatch.setattr(service, "_generate_translation", all_bad)
                failed = await service.perform_translation_ensemble(
                    session,
                    text="Another noisy pump",
                    models=["a", "b"],
                    source_lang="en",
                    target_lang="ru",
                    mode="full",
                )
                assert failed["passed"] is False
                assert failed["hitl_required"] is True
                pending = await service.list_uncertain(session)
                assert pending["total"] == 1
                assert len(pending["examples"][0]["variants"]) == 2

        _run(_scenario())

    def test_history_isolated_and_metrics(self, factory):
        async def _scenario():
            async with factory() as session:
                await service.save_history(
                    session,
                    "user-1",
                    {
                        "source_text": "Hello",
                        "source_lang": "en",
                        "target_lang": "ru",
                        "mode": "hybrid",
                        "model_used": "m",
                        "translated_text": "Привет",
                        "quality_score": 1.0,
                        "tm_hit": True,
                        "hitl_required": False,
                    },
                )
                await service.save_history(
                    session,
                    "user-2",
                    {
                        "source_text": "Bye",
                        "source_lang": "en",
                        "target_lang": "ru",
                        "mode": "basic",
                        "model_used": "m",
                        "translated_text": "Пока",
                        "quality_score": 0.8,
                        "tm_hit": False,
                        "hitl_required": True,
                    },
                )
                user1 = await service.list_history(session, "user-1")
                assert len(user1) == 1
                assert user1[0]["translated_text"] == "Привет"
                metrics = await service.translation_metrics(session)
                assert metrics["total_translations"] == 2
                assert metrics["tm_hits"] == 1
                assert metrics["hitl_required"] == 1
                assert await service.clear_history(session, "user-1") == 1
                assert await service.list_history(session, "user-1") == []
                assert len(await service.list_history(session, "user-2")) == 1

        _run(_scenario())
