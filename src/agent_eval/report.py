from __future__ import annotations

import html
import re
from collections import Counter
from functools import lru_cache
from importlib.resources import files
from typing import Literal

from jinja2 import Environment, StrictUndefined, Template, select_autoescape

from agent_eval.results import Summary, summary_json

ReportFormat = Literal["md", "html", "json"]


# Characters that start Markdown links, images, code, emphasis and strikethrough.
_MD_MARKUP = re.compile(r"([\\`*\[\]~])")


def _md(value: str) -> str:
    """A label as literal text in a Markdown table cell: no markup, HTML or cell breaks."""
    value = html.escape(_MD_MARKUP.sub(r"\\\1", value))
    return value.replace("|", "&#124;").replace("\n", " ").replace("\r", " ")


def _count(value: int | None) -> str:
    return "unknown" if value is None else str(value)


def format_usd(value: float | None) -> str:
    """Hide float summation noise such as 0.30000000000000004 without dropping small costs."""
    if value is None:
        return "unknown"
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _downgraded(summary: Summary) -> list[tuple[str, int, int]]:
    """(model, attempts that asked for docker but ran on the host, attempts), where any did."""
    rows = []
    for model in summary.models:
        count = sum(u.attempts for u in model.isolation if u.requested != u.used)
        if count:
            rows.append((model.model, count, model.attempts))
    return rows


@lru_cache(maxsize=1)
def _html_template() -> Template:
    environment = Environment(autoescape=select_autoescape(default=True), undefined=StrictUndefined)
    environment.filters["usd"] = format_usd
    environment.filters["pct"] = format_pct
    environment.filters["heat"] = heat_level
    environment.filters["count"] = _count
    source = files("agent_eval").joinpath("templates/report.html").read_text(encoding="utf-8")
    return environment.from_string(source)


def render_report(summary: Summary, fmt: ReportFormat) -> str:
    if fmt == "json":
        return summary_json(summary)
    task_lookup = {m.model: {s.task_id: s for s in m.tasks} for m in summary.models}
    category_lookup = {m.model: {c.category: c for c in m.categories} for m in summary.models}
    category_sizes = Counter(summary.task_categories.values())
    categories = sorted(category_sizes)
    if fmt == "md":
        boot = summary.bootstrap
        level = f"{boot.confidence:.0%}"
        priced = summary.pricing is not None
        header = (
            f"| Model | Pass@1 | {level} CI | Pass@k | Mean (s) | Median (s) | "
            "Input / output tokens | Cost (USD) |"
        )
        rule = "| --- | ---: | ---: | --- | ---: | ---: | --- | --- |"
        if priced:
            header += " Estimated cost (USD, estimated) |"
            rule += " ---: |"
        lines = [
            "# Coding task comparison",
            "",
            f"{summary.attempts} attempts. Pass rates are task-macro-averaged. "
            "Missing usage is unknown.",
            "",
            f"{level} CI: {boot.method}, {boot.resamples} resamples, seed {boot.seed}.",
            "",
            header,
            rule,
        ]
        for model in summary.models:
            estimates = ", ".join(f"{k}: {v:.1%}" for k, v in model.pass_at_k.items())
            low, high = model.pass_at_1_ci
            row = (
                f"| {_md(model.model)} | {model.pass_at_1:.1%} | {low:.1%}–{high:.1%} | "
                f"{estimates} | "
                f"{model.mean_wall_time_s:.3f} | {model.median_wall_time_s:.3f} | "
                f"{_count(model.input_tokens)} / {_count(model.output_tokens)} | "
                f"{format_usd(model.cost_usd)} |"
            )
            if priced:
                row += f" {format_usd(model.estimated_cost_usd)} |"
            lines.append(row)
        lines.extend(["", "## Per-task passes / attempts", ""])
        lines.append("| Task | " + " | ".join(_md(m.model) for m in summary.models) + " |")
        lines.append("| --- | " + " | ".join("---:" for _ in summary.models) + " |")
        for task in summary.task_ids:
            cells = []
            for model in summary.models:
                score = task_lookup[model.model].get(task)
                cells.append(f"{score.passed}/{score.attempts}" if score else "—")
            lines.append(f"| {_md(task)} | " + " | ".join(cells) + " |")
        lines.extend(["", "## Pass@1 by category", ""])
        lines.append(
            "| Category | Tasks | " + " | ".join(_md(m.model) for m in summary.models) + " |"
        )
        lines.append("| --- | ---: | " + " | ".join("---:" for _ in summary.models) + " |")
        for category in categories:
            count = category_sizes[category]
            cells = []
            for model in summary.models:
                found = category_lookup[model.model].get(category)
                cells.append(f"{found.pass_at_1:.1%}" if found else "—")
            lines.append(f"| {_md(category)} | {count} | " + " | ".join(cells) + " |")
        if summary.comparisons:
            lines.extend(["", "## Paired comparisons where intervals overlap", ""])
            for item in summary.comparisons:
                lines.append(
                    f"- {_md(item.model_a)} − {_md(item.model_b)}: {item.diff:+.1%} "
                    f"(paired {level} CI {item.ci_low:+.1%} to {item.ci_high:+.1%}). "
                    f"{_md(item.note)}"
                )
        lines.extend(
            [
                "",
                "Reported totals may be partial. Usage coverage (attempts with input/output/cost):",
                "",
            ]
        )
        for model in summary.models:
            lines.append(
                f"- {_md(model.model)}: {model.input_tokens_reported}/"
                f"{model.output_tokens_reported}/{model.cost_reported} of {model.attempts}."
            )
        if summary.pricing is not None:
            pricing = summary.pricing
            lines.extend(
                [
                    "",
                    f"Estimated cost uses pricing {_md(pricing.version)} list prices "
                    f"({pricing.currency}) times provider-reported token counts. It is an "
                    "estimate, not a billed amount, and is never added to reported cost.",
                    "",
                    "Estimated cost coverage (attempts with both token counts and a list price):",
                    "",
                ]
            )
            for model in summary.models:
                lines.append(
                    f"- {_md(model.model)}: {model.estimated_cost_attempts} of {model.attempts}."
                )
        lines.extend(
            [
                "",
                "Retries after transient provider errors: "
                + ", ".join(f"{_md(m.model)} {m.retries}" for m in summary.models)
                + ".",
            ]
        )
        downgraded = _downgraded(summary)
        if downgraded:
            lines.extend(
                [
                    "",
                    "Isolation downgraded (docker requested, ran on the host): "
                    + ", ".join(
                        f"{_md(name)} {count} of {total}" for name, count, total in downgraded
                    )
                    + ".",
                ]
            )
        return "\n".join(lines) + "\n"
    if fmt != "html":
        raise ValueError(f"unsupported report format: {fmt}")
    max_time = max(t for m in summary.models for t in m.wall_times_s) or 1
    return _html_template().render(
        summary=summary,
        max_time=max_time,
        categories=categories,
        category_sizes=category_sizes,
        category_lookup=category_lookup,
        task_lookup=task_lookup,
        level=f"{summary.bootstrap.confidence:.0%}",
        downgraded=_downgraded(summary),
    )


def format_pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def heat_level(value: float) -> int:
    """Five equal-width pass-rate bands, 0 (0-20%) to 4 (80-100%), for the heatmap colours."""
    return min(4, max(0, int(value * 5)))
