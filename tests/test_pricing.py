"""Pricing math, the versioned pricing file, and the separate *estimated* cost column."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from agent_eval.cli import main
from agent_eval.engine import run_config
from agent_eval.pricing import ModelPrice, PricingTable, apply_pricing, estimate_cost, load_pricing
from agent_eval.report import render_report
from agent_eval.results import Attempt, Summary, summarize
from agent_eval.runners import register_runner
from agent_eval.runners.base import Generation
from agent_eval.specs import TaskSpec

ROOT = Path(__file__).resolve().parent.parent
PRICING_FILE = ROOT / "pricing" / "2026-10.yaml"


def attempt(
    model: str,
    task: str = "t1",
    repeat: int = 1,
    *,
    input_tokens: int | None = 1_000_000,
    output_tokens: int | None = 500_000,
    cost_usd: float | None = 0.25,
) -> Attempt:
    return Attempt.model_validate(
        {
            "attempt_id": f"{model}-{task}-{repeat}",
            "model": model,
            "runner": "openai",
            "task_id": task,
            "repeat": repeat,
            "outcome": "pass",
            "wall_time_s": 1.0,
            "generation_time_s": 1.0,
            "grading_time_s": 0.0,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "artifacts": "attempts/x",
        }
    )


def table() -> PricingTable:
    return PricingTable.model_validate(
        {
            "version": "2026-10",
            "source": "test list prices",
            "models": {
                "cheap": {"input_per_million": 3.0, "output_per_million": 15.0},
                "free": {"input_per_million": 0.0, "output_per_million": 0.0},
            },
        }
    )


def test_bundled_pricing_file_loads() -> None:
    pricing = load_pricing(PRICING_FILE)
    assert pricing.version == "2026-10"
    assert pricing.currency == "USD"
    assert "claude-sonnet-5" in pricing.models
    assert "gpt-6-sol" in pricing.models
    assert len(pricing.models) >= 6
    for price in pricing.models.values():
        assert price.input_per_million >= 0 and price.output_per_million >= 0


@pytest.mark.parametrize(
    "price,input_tokens,output_tokens,expected",
    [
        (ModelPrice(input_per_million=3.0, output_per_million=15.0), 1_000_000, 500_000, 10.5),
        (ModelPrice(input_per_million=3.0, output_per_million=15.0), 0, 0, 0.0),
        (ModelPrice(input_per_million=0.27, output_per_million=1.1), 250_000, 1_000, 0.0686),
        (ModelPrice(input_per_million=3.0, output_per_million=15.0), None, 10, None),
        (ModelPrice(input_per_million=3.0, output_per_million=15.0), 10, None, None),
    ],
)
def test_estimate_cost_math(
    price: ModelPrice, input_tokens: int | None, output_tokens: int | None, expected: float | None
) -> None:
    result = estimate_cost(price, input_tokens, output_tokens)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize(
    "content",
    [
        "version: '2026-10'\nmodels: {}\n",
        "version: 'October'\nmodels: {a: {input_per_million: 1, output_per_million: 2}}\n",
        "version: '2026-10'\nmodels: {a: {input_per_million: -1, output_per_million: 2}}\n",
        "version: '2026-10'\nmodels: {a: {input_per_million: 1, output_per_million: 2, x: 1}}\n",
        "version: '2026-10'\nmodels: {a: {input_per_million: 1}}\n",
        "version: [unclosed\n",
        "",
    ],
)
def test_invalid_pricing_files_are_rejected(tmp_path: Path, content: str) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises((ValueError, yaml.YAMLError)):
        load_pricing(path)


def test_apply_pricing_keeps_reported_cost_separate() -> None:
    rows = [
        attempt("cheap", "t1", 1),
        attempt("cheap", "t2", 1, input_tokens=2_000_000, output_tokens=1_000_000),
        attempt("cheap", "t3", 1, input_tokens=None, output_tokens=10),
        attempt("unpriced", "t1", 1),
    ]
    original = summarize(rows)
    priced = apply_pricing(original, table(), rows)
    by_name = {model.model: model for model in priced.models}
    assert by_name["cheap"].estimated_cost_usd == pytest.approx(10.5 + 21.0)
    assert by_name["cheap"].estimated_cost_attempts == 2
    assert by_name["cheap"].cost_usd == pytest.approx(0.75)
    assert by_name["cheap"].cost_reported == 3
    assert by_name["unpriced"].estimated_cost_usd is None
    assert by_name["unpriced"].estimated_cost_attempts == 0
    assert by_name["unpriced"].cost_usd == pytest.approx(0.25)
    assert priced.pricing is not None
    assert priced.pricing.version == "2026-10" and priced.pricing.source == "test list prices"
    # The input summary is unchanged, and old summaries without pricing still load.
    assert original.pricing is None
    assert all(model.estimated_cost_usd is None for model in original.models)
    loaded = Summary.model_validate_json(original.model_dump_json())
    assert loaded.pricing is None


def test_free_price_is_an_estimate_not_unknown() -> None:
    rows = [attempt("free", cost_usd=None)]
    priced = apply_pricing(summarize(rows), table(), rows)
    [model] = priced.models
    assert model.estimated_cost_usd == 0.0
    assert model.estimated_cost_attempts == 1
    assert model.cost_usd is None


def test_markdown_report_has_a_separate_estimated_column() -> None:
    rows = [
        attempt("cheap", "t1", 1),
        attempt("cheap", "t2", 1, input_tokens=None, output_tokens=None),
    ]
    summary = apply_pricing(summarize(rows), table(), rows)
    md = render_report(summary, "md")
    header = md.splitlines()[6]
    assert header.endswith("| Cost (USD) | Estimated cost (USD, estimated) |")
    row = next(line for line in md.splitlines() if line.startswith("| cheap |"))
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[-2:] == ["0.5", "10.5"]  # reported cost first, estimate in its own cell
    assert "Estimated cost uses pricing 2026-10 list prices (USD)" in md
    assert "- cheap: 1 of 2." in md
    plain = render_report(summarize(rows), "md")
    assert "Estimated cost" not in plain and "estimated)" not in plain


def test_html_report_has_a_separate_estimated_column() -> None:
    rows = [
        attempt("cheap", "t1", 1),
        attempt("cheap", "t2", 1, input_tokens=None, output_tokens=None),
    ]
    summary = apply_pricing(summarize(rows), table(), rows)
    html = render_report(summary, "html")
    header = re.search(r"<thead>.*?</thead>", html, re.S)
    assert header
    cells = re.findall(r"<th ([^>]*)>(.*?)</th>", header.group(0))
    sortable = [text for attrs, text in cells if "data-sort=" in attrs]
    assert sortable[-1] == "Estimated cost USD (estimated)"
    assert "Cost USD" in sortable
    assert "Estimated cost</strong> uses pricing 2026-10 list prices (USD)" in html
    assert "1/2 estimated" in html
    body = html.split("</thead>")[1].split("</table>")[0]
    body_row = re.search(r"<tr>.*?</tr>", body, re.S)
    assert body_row
    assert body_row.group(0).count("data-value=") == len(sortable)
    plain = render_report(summarize(rows), "html")
    assert "Estimated cost" not in plain


def test_cli_report_with_pricing(tmp_path: Path) -> None:
    results = tmp_path / "results.jsonl"
    out = tmp_path / "run"
    rows = [attempt("cheap", "answer", 1, input_tokens=1_000_000, output_tokens=0, cost_usd=0.25)]
    out.mkdir()
    results.write_text("\n".join(row.model_dump_json() for row in rows) + "\n", encoding="utf-8")
    target = tmp_path / "report.md"
    assert main(["report", str(results), "--pricing", str(PRICING_FILE), "--out", str(target)]) == 0
    text = target.read_text()
    assert "Estimated cost (USD, estimated)" in text
    assert "| 0.25 | unknown |" in text  # cheap is not in the bundled file
    bad = tmp_path / "bad.yaml"
    bad.write_text("version: nope\n", encoding="utf-8")
    assert main(["report", str(results), "--pricing", str(bad)]) == 2


def test_cli_run_with_pricing_writes_estimates(config_path: Path, tmp_path: Path) -> None:
    class PricedRunner:
        async def generate(self, task: TaskSpec, workdir: Path) -> Generation:
            (workdir / task.module_entrypoint).write_text(
                "def answer(): return 42\n", encoding="utf-8"
            )
            return Generation("code", 1_000_000, 0, 0.25)

    def factory(options: dict[str, Any], *, task_path: Path) -> PricedRunner:
        return PricedRunner()

    register_runner("priced-test", factory)
    # Slow CI or emulated hosts need more than the fixture's 3 s to start pytest.
    task_yaml = config_path.parent / "task" / "task.yaml"
    spec = yaml.safe_load(task_yaml.read_text(encoding="utf-8"))
    spec["timeout_s"] = 60
    task_yaml.write_text(yaml.safe_dump(spec), encoding="utf-8")
    config = tmp_path / "priced.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [{"name": "claude-sonnet-5", "runner": "priced-test"}],
                "tasks": [str(config_path.parent / "task" / "task.yaml")],
                "repeats": 1,
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "priced-out"
    assert main(["run", str(config), "--out", str(out), "--pricing", str(PRICING_FILE)]) == 0
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    [model] = summary["models"]
    assert model["cost_usd"] == 0.25
    assert model["estimated_cost_usd"] == pytest.approx(3.0)
    assert model["estimated_cost_attempts"] == 1
    assert summary["pricing"]["version"] == "2026-10"
    html = (out / "report.html").read_text(encoding="utf-8")
    assert "Estimated cost USD (estimated)" in html


def test_run_config_applies_pricing_to_summary(config_path: Path, tmp_path: Path) -> None:
    class TokenRunner:
        async def generate(self, task: TaskSpec, workdir: Path) -> Generation:
            (workdir / task.module_entrypoint).write_text(
                "def answer(): return 42\n", encoding="utf-8"
            )
            return Generation("code", 2_000_000, 1_000_000, None)

    def factory(options: dict[str, Any], *, task_path: Path) -> TokenRunner:
        return TokenRunner()

    register_runner("token-test", factory)
    config = tmp_path / "tokens.yaml"
    config.write_text(
        yaml.safe_dump(
            {
                "models": [{"name": "cheap", "runner": "token-test"}],
                "tasks": [str(config_path.parent / "task" / "task.yaml")],
                "repeats": 1,
            }
        ),
        encoding="utf-8",
    )
    rows = asyncio.run(run_config(config, tmp_path / "token-out", pricing=table()))
    assert rows[0].cost_usd is None
    summary = json.loads((tmp_path / "token-out" / "summary.json").read_text(encoding="utf-8"))
    assert summary["models"][0]["estimated_cost_usd"] == pytest.approx(21.0)
    assert summary["models"][0]["estimated_cost_attempts"] == 1
    assert summary["models"][0]["cost_usd"] is None
    html = (tmp_path / "token-out" / "report.html").read_text(encoding="utf-8")
    assert "Estimated cost" in html
