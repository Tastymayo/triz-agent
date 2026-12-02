# tests/unit/test_eval_datasets.py
"""Генерация eval-датасетов ТРИЗ."""

import json

from scripts.eval.prepare_eval_datasets import main


def _run(output_dir, sizes="10,20", seed="42"):
    return main(
        [
            "--sizes",
            sizes,
            "--seed",
            seed,
            "--output-dir",
            str(output_dir),
        ]
    )


class TestEvalDatasets:
    def test_generates_requested_sizes_and_manifest(self, tmp_path):
        assert _run(tmp_path) == 0

        manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
        assert [item["size"] for item in manifest["datasets"]] == [10, 20]
        assert manifest["seed"] == 42
        assert manifest["available_cases"] >= 1000

        for size in (10, 20):
            payload = json.loads(
                (tmp_path / f"triz_{size}.json").read_text(encoding="utf-8")
            )
            assert len(payload["tasks"]) == size
            assert len(payload["references"]) == size
            assert len(payload["ids"]) == size
            assert len(payload["domains"]) == size
            assert len(payload["methods"]) == size

    def test_sizes_are_nested_and_deterministic(self, tmp_path):
        _run(tmp_path)
        first = (tmp_path / "triz_10.json").read_bytes()

        _run(tmp_path)
        second = (tmp_path / "triz_10.json").read_bytes()
        assert first == second

        small = json.loads((tmp_path / "triz_10.json").read_text(encoding="utf-8"))
        large = json.loads((tmp_path / "triz_20.json").read_text(encoding="utf-8"))
        assert small["ids"] == large["ids"][:10]

    def test_first_slice_is_balanced_by_domain(self, tmp_path):
        _run(tmp_path)
        payload = json.loads((tmp_path / "triz_10.json").read_text(encoding="utf-8"))
        assert len(set(payload["domains"])) == 10

    def test_dry_run_writes_nothing(self, tmp_path):
        code = main(
            [
                "--sizes",
                "10",
                "--output-dir",
                str(tmp_path),
                "--dry-run",
            ]
        )
        assert code == 0
        assert not (tmp_path / "manifest.json").exists()
        assert not (tmp_path / "triz_10.json").exists()

    def test_size_larger_than_available_is_skipped(self, tmp_path):
        code = main(
            [
                "--sizes",
                "10,99999",
                "--output-dir",
                str(tmp_path),
            ]
        )
        assert code == 0
        manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
        assert [item["size"] for item in manifest["datasets"]] == [10]
        assert manifest["skipped_sizes"][0]["size"] == 99999
