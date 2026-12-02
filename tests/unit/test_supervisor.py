# tests/unit/test_supervisor.py
"""Юнит-тесты Supervisor: сценарии оркестрации, бюджет, откаты."""

import pytest

from backend.agents.supervisor import Supervisor


class FakeValidator:
    def __init__(self, results=None):
        self.results = list(results or [True])
        self.calls = 0
        self._last = None

    async def process(self, state):
        passed = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        state["validation_passed"] = passed
        state["validator_errors"] = [] if passed else ["broken"]
        state["validator_warnings"] = []
        self._last = {"passed": passed}
        state.setdefault("reasoning_log", []).append(
            {"agent": "Validator", "passed": passed}
        )
        return state

    def get_last_result(self):
        return self._last


class FakeCritic:
    def __init__(self, scores, failed=False, suggestions=None):
        self.scores = list(scores)
        self.failed = failed
        self.suggestions = list(suggestions or [])
        self.calls = 0
        self._last = None

    async def process(self, state):
        score = self.scores[min(self.calls, len(self.scores) - 1)]
        self.calls += 1
        state["critic_score"] = score
        state["critic_failed"] = self.failed
        state["critic_suggestions"] = list(self.suggestions)
        state["critic_passed"] = (
            not self.failed and score is not None and score >= 7.0
        )
        self._last = {"overall_score": score, "failed": self.failed}
        state.setdefault("reasoning_log", []).append(
            {"agent": "Critic", "score": score}
        )
        return state

    def get_last_result(self):
        return self._last


class FakeEditor:
    def __init__(self, changes=None, fail_on=None):
        self.changes = list(changes or [True])
        self.fail_on = set(fail_on or [])
        self.calls = 0
        self._last = None

    async def process(self, state):
        self.calls += 1
        index = self.calls
        changed = self.changes[min(index - 1, len(self.changes) - 1)]
        failed = index in self.fail_on

        original = state.get("proposed_solution", "")
        if failed:
            state["proposed_solution"] = "BROKEN"
        elif changed:
            state["proposed_solution"] = f"{original} [edit {index}]"

        state["editor_changed"] = changed
        state["editor_failed"] = failed
        state["editor_original"] = original
        state["editor_corrected"] = state["proposed_solution"]
        state["editor_iterations"] = state.get("editor_iterations", 0) + 1
        self._last = {"changed": changed, "failed": failed}
        state.setdefault("reasoning_log", []).append(
            {"agent": "Editor", "changed": changed}
        )
        return state

    def get_last_result(self):
        return self._last


def make_supervisor(
    validator=None,
    critic=None,
    editor=None,
    max_iterations=3,
) -> Supervisor:
    supervisor = Supervisor(max_iterations=max_iterations, engine="ollama")
    supervisor._get_validator = lambda: validator or FakeValidator()
    supervisor._get_critic = lambda: critic if critic is not None else FakeCritic([8.0])
    supervisor._get_editor = lambda: editor if editor is not None else FakeEditor()
    return supervisor


def make_state(**overrides):
    state = {
        "project_name": "Test",
        "task_text": "task",
        "desired_result": "result",
        "proposed_solution": "original solution",
        "recommended_methods": ["ifr"],
    }
    state.update(overrides)
    return state


class TestDisabledAgents:
    async def test_agents_disabled_returns_after_validator(self):
        validator = FakeValidator()
        critic = FakeCritic([8.0])
        editor = FakeEditor()
        supervisor = make_supervisor(validator, critic, editor)

        state = await supervisor.process(
            make_state(use_critic=False, use_editor=False)
        )

        assert validator.calls == 1
        assert critic.calls == 0
        assert editor.calls == 0
        assert state["supervisor_stopped_reason"] == "agents_disabled"
        assert state["supervisor_iterations"] == 0

    async def test_critic_failed_stops_early(self):
        validator = FakeValidator()
        critic = FakeCritic([8.0], failed=True)
        editor = FakeEditor()
        supervisor = make_supervisor(validator, critic, editor)

        state = await supervisor.process(make_state())

        assert critic.calls == 1
        assert editor.calls == 0
        assert state["supervisor_stopped_reason"] == "critic_failed"
        assert state["supervisor_final"] is False

    async def test_editor_disabled_returns_after_critic(self):
        critic = FakeCritic([8.0])
        editor = FakeEditor()
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state(use_editor=False))

        assert critic.calls == 1
        assert editor.calls == 0
        assert state["supervisor_stopped_reason"] == "editor_disabled"
        assert state["supervisor_final"] is True

    async def test_ephemeral_keys_are_reset(self):
        supervisor = make_supervisor()

        state = await supervisor.process(
            make_state(
                use_critic=False,
                use_editor=False,
                critic_score=9.9,
                validator_errors=["stale"],
                reasoning_log=[{"old": True}],
                editor_changed=True,
            )
        )

        assert "critic_score" not in state
        assert state["validator_errors"] == []
        assert {"old": True} not in state["reasoning_log"]
        assert state["editor_changed"] is False


class TestConvergence:
    async def test_converged_without_edits(self):
        critic = FakeCritic([8.0])
        editor = FakeEditor()
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state())

        assert editor.calls == 0
        assert state["supervisor_iterations"] == 0
        assert state["supervisor_budget"] == 0
        assert state["supervisor_stopped_reason"] == "converged"
        assert state["supervisor_final"] is True

    async def test_converged_after_one_edit(self):
        validator = FakeValidator([True, True])
        critic = FakeCritic([5.0, 8.0])
        editor = FakeEditor([True])
        supervisor = make_supervisor(validator, critic, editor)

        state = await supervisor.process(make_state())

        assert editor.calls == 1
        assert state["supervisor_iterations"] == 1
        assert state["supervisor_budget"] == 2
        assert state["supervisor_stopped_reason"] == "converged"
        assert state["supervisor_final"] is True
        assert state["proposed_solution"].endswith("[edit 1]")

    async def test_no_change_stops_loop(self):
        critic = FakeCritic([5.0])
        editor = FakeEditor([False])
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state())

        assert editor.calls == 1
        assert state["supervisor_stopped_reason"] == "no_change"
        assert state["supervisor_final"] is False
        assert state["proposed_solution"] == "original solution"


class TestRollbacks:
    async def test_rollback_on_editor_error(self):
        critic = FakeCritic([5.0, 5.0])
        editor = FakeEditor([True], fail_on={1})
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state())

        assert state["editor_rolled_back"] is True
        assert state["supervisor_stopped_reason"] == "rollback_error"
        assert state["proposed_solution"] == "original solution"
        assert state["supervisor_iterations"] == 1

    async def test_rollback_on_score_regression(self):
        critic = FakeCritic([5.0, 4.0])
        editor = FakeEditor([True])
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state())

        assert state["editor_rolled_back"] is True
        assert state["supervisor_stopped_reason"] == "rollback_regression"
        assert state["critic_score"] == 5.0
        assert state["proposed_solution"] == "original solution"

    async def test_rollback_preserves_reasoning_log(self):
        critic = FakeCritic([5.0, 4.0])
        editor = FakeEditor([True])
        supervisor = make_supervisor(critic=critic, editor=editor)

        state = await supervisor.process(make_state())

        agents = [entry["agent"] for entry in state["reasoning_log"]]
        assert "Supervisor" in agents
        assert agents.count("Editor") == 1


class TestBudget:
    async def test_budget_exhausted_with_zero_iterations(self):
        critic = FakeCritic([5.0])
        editor = FakeEditor()
        supervisor = make_supervisor(critic=critic, editor=editor, max_iterations=0)

        state = await supervisor.process(make_state())

        assert editor.calls == 0
        assert state["supervisor_stopped_reason"] == "budget_exhausted"
        assert state["supervisor_budget"] == 0

    async def test_budget_clamped_by_max_iterations(self):
        validator = FakeValidator([True, True])
        critic = FakeCritic([3.0, 4.0])
        editor = FakeEditor([True])
        supervisor = make_supervisor(
            validator, critic, editor, max_iterations=1
        )

        state = await supervisor.process(make_state())

        assert editor.calls == 1
        assert state["supervisor_budget"] == 1
        assert state["supervisor_stopped_reason"] == "max_iterations"
        assert state["supervisor_final"] is False

    @pytest.mark.parametrize(
        ("score", "passed", "suggestions", "expected"),
        [
            (None, True, [], 3),
            (3.0, True, [], 3),
            (4.9, True, [], 3),
            (5.0, True, [], 2),
            (6.9, True, [], 2),
            (7.0, True, [], 0),
            (7.0, False, [], 1),
            (8.0, True, ["fix"], 1),
        ],
    )
    def test_adaptive_budget_table(self, score, passed, suggestions, expected):
        state = {
            "critic_score": score,
            "validation_passed": passed,
            "critic_suggestions": suggestions,
        }
        assert Supervisor._adaptive_budget(state) == expected


class TestPredicates:
    def test_needs_correction_critic_failed(self):
        assert not Supervisor._needs_correction({"critic_failed": True})

    def test_needs_correction_no_score_and_passed(self):
        assert not Supervisor._needs_correction(
            {"validation_passed": True, "critic_score": None}
        )

    def test_needs_correction_no_score_and_failed(self):
        assert Supervisor._needs_correction(
            {"validation_passed": False, "critic_score": None}
        )

    def test_needs_correction_low_score(self):
        assert Supervisor._needs_correction(
            {"validation_passed": True, "critic_score": 6.9}
        )

    def test_needs_correction_high_score(self):
        assert not Supervisor._needs_correction(
            {"validation_passed": True, "critic_score": 8.0}
        )

    def test_needs_correction_with_suggestions(self):
        assert Supervisor._needs_correction(
            {
                "validation_passed": True,
                "critic_score": 8.0,
                "critic_suggestions": ["add numbers"],
            }
        )

    def test_is_improvement_score_up(self):
        assert Supervisor._is_improvement(
            {"critic_score": 5.0}, {"critic_score": 8.0}
        )

    def test_is_improvement_score_down(self):
        assert not Supervisor._is_improvement(
            {"critic_score": 8.0}, {"critic_score": 5.0}
        )

    def test_is_improvement_equal_score(self):
        assert not Supervisor._is_improvement(
            {"critic_score": 7.0, "validation_passed": True},
            {"critic_score": 7.0, "validation_passed": True},
        )

    def test_is_improvement_validation(self):
        assert Supervisor._is_improvement(
            {"validation_passed": False}, {"validation_passed": True}
        )
        assert not Supervisor._is_improvement(
            {"validation_passed": True}, {"validation_passed": False}
        )

    def test_is_improvement_critic_failed(self):
        assert not Supervisor._is_improvement(
            {"critic_score": 5.0},
            {"critic_score": 9.0, "critic_failed": True},
        )

    def test_compute_final(self):
        assert not Supervisor._compute_final({"critic_failed": True})
        assert not Supervisor._compute_final({"validation_passed": False})
        assert not Supervisor._compute_final(
            {"validation_passed": True, "critic_score": 6.9}
        )
        assert Supervisor._compute_final(
            {"validation_passed": True, "critic_score": 7.0}
        )
        assert Supervisor._compute_final(
            {"validation_passed": True, "critic_score": None}
        )


class TestSnapshot:
    def test_snapshot_and_restore(self):
        state = {
            "proposed_solution": "old",
            "items": [1, 2],
            "reasoning_log": [{"agent": "Validator"}],
            "editor_rolled_back": False,
        }
        snapshot = Supervisor._snapshot(state)

        state["items"].append(3)
        state["proposed_solution"] = "new"
        state["extra"] = "value"

        Supervisor._restore(state, snapshot)

        assert state["items"] == [1, 2]
        assert state["proposed_solution"] == "old"
        assert "extra" not in state
        assert state["reasoning_log"] == [{"agent": "Validator"}]


class TestStatus:
    def test_get_status(self):
        supervisor = make_supervisor()
        supervisor._validator = FakeValidator()
        supervisor._validator._last = {"passed": True}
        supervisor._critic = FakeCritic([8.0])
        supervisor._critic._last = {"overall_score": 8.0}
        supervisor._iteration = 2

        status = supervisor.get_status()

        assert status == {
            "iterations": 2,
            "validator_passed": True,
            "critic_score": 8.0,
        }

    def test_get_status_without_runs(self):
        supervisor = make_supervisor()
        assert supervisor.get_status() == {
            "iterations": 0,
            "validator_passed": False,
            "critic_score": 0,
        }
