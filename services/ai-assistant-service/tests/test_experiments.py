"""Smoke-test the experiment runner end to end with the fake client (checks wiring, not model quality)."""
import json
import os
import shutil

import pytest

from app import experiments
from app.config import settings
from tests.conftest import ROOT


@pytest.mark.asyncio
async def test_runner_writes_log_report_and_recommendation(fake_llm, blobs, monkeypatch):
    os.makedirs(settings.eval_dir, exist_ok=True)
    shutil.copy(os.path.join(ROOT, "eval", "eval_set.json"), os.path.join(settings.eval_dir, "eval_set.json"))
    monkeypatch.setattr(settings, "collection", "t_exp")
    data = await experiments.run(experiments.ALL)
    assert experiments.status.get("error") is None, experiments.status
    assert set(data["experiments"]) == set(experiments.ALL)
    assert data["experiments"]["G1"]["variants"]["guardrails"]["pass_rate"] == 1.0
    d = experiments.results_dir()
    for f in ("experiment_log.csv", "results.json", "report.md", "recommended.env"):
        assert os.path.exists(os.path.join(d, f)), f
    assert "TOP_K=" in open(os.path.join(d, "recommended.env")).read()
