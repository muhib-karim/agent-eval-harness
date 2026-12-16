---
version: alpha
name: Agent Eval Statistical Monograph
description: >-
  Swiss statistical measurement monograph for agent-eval-harness — self-contained
  single-file HTML evidence reports with mineral archival paper light mode, instrument
  slate dark mode, 1px structural hairlines, tabular-nums sortable leaderboard, inline
  SVG bootstrap interval whiskers, 5-band category heatmaps, and timing distribution ticks.
colors:
  bg: "#f6f7f8"
  surface: "#ffffff"
  head: "#eef1f4"
  sunken: "#eff2f5"
  ink: "#111b26"
  muted: "#485868"
  faint: "#677787"
  line: "#d4dce4"
  line-strong: "#9aa8b6"
  accent: "#0b6661"
  accent-deep: "#084c48"
  whisker: "#3f4f5e"
  track: "#dde3ea"
  heat-0-bg: "#f1f4f6"
  heat-0-fg: "#111b26"
  heat-1-bg: "#d2e9e5"
  heat-1-fg: "#111b26"
  heat-2-bg: "#96cec6"
  heat-2-fg: "#111b26"
  heat-3-bg: "#3c9a90"
  heat-3-fg: "#071419"
  heat-4-bg: "#0b5c57"
  heat-4-fg: "#ffffff"
  dark:
    bg: "#0c1117"
    surface: "#121a22"
    head: "#17212b"
    sunken: "#0e151c"
    ink: "#e6edf3"
    muted: "#98a9b9"
    faint: "#718395"
    line: "#263340"
    line-strong: "#425466"
    accent: "#4dc3b7"
    accent-deep: "#7fd6cc"
    whisker: "#98a9b9"
    track: "#23303d"
    heat-0-bg: "#17212b"
    heat-0-fg: "#e6edf3"
    heat-1-bg: "#1b4542"
    heat-1-fg: "#e6edf3"
    heat-2-bg: "#246660"
    heat-2-fg: "#ffffff"
    heat-3-bg: "#54bfb3"
    heat-3-fg: "#071419"
    heat-4-bg: "#93e4db"
    heat-4-fg: "#071419"
typography:
  display-lg:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    fontSize: 30px
    fontWeight: 600
    lineHeight: 1.18
    letterSpacing: -0.5px
  heading-md:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: -0.2px
  heading-sm:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    fontSize: 15px
    fontWeight: 600
    lineHeight: 1.35
    letterSpacing: 0px
  body-md:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 1.55
    letterSpacing: 0px
  table-cell:
    fontFamily: "system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 1.45
    letterSpacing: 0px
    fontFeature: "tnum"
  mono-meta:
    fontFamily: "ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 1.4
    letterSpacing: 0.1px
    fontFeature: "tnum"
rounded:
  none: 0px
  xs: 4px
  sm: 6px
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  xxl: 32px
  section: 40px
  gutter: 24px
motion:
  sort:
    duration: 120ms
    delay: 0ms
    timingFunction: "ease-out"
components:
  facts-bar:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.mono-meta}"
    rounded: "{rounded.xs}"
    padding: "{spacing.md} {spacing.lg}"
  data-table:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.table-cell}"
    rounded: "{rounded.xs}"
    padding: "{spacing.sm} {spacing.md}"
  whisker-plot:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    typography: "{typography.table-cell}"
    rounded: "{rounded.xs}"
    padding: "{spacing.sm} {spacing.md}"
  heatmap-cell:
    backgroundColor: "{colors.heat-4-bg}"
    textColor: "{colors.heat-4-fg}"
    typography: "{typography.table-cell}"
    rounded: "{rounded.none}"
  footer:
    backgroundColor: "{colors.bg}"
    textColor: "{colors.muted}"
    typography: "{typography.mono-meta}"
    padding: "{spacing.lg} 0px {spacing.xxl} 0px"
---

# agent-eval-harness · Design System

## Overview

`agent-eval-harness` generates single-file, zero-asset HTML evidence reports (`src/agent_eval/templates/report.html`) that serve both as offline audit artifacts and as the live GitHub Pages site (`site/index.html`, `site/demo/`, `site/history/`). Its visual language is a **Swiss statistical measurement monograph** modeled on Tufte's quantitative tables and whisker plots: mineral laboratory paper (`{colors.bg}`), crisp `1px` rules (`{colors.line}`), strict `tabular-nums` alignment across every statistical column, inline vector confidence-interval plots, and explicit reporting of uncertainty (`95% CI`, paired bootstrap overlaps, `unknown` token coverage).

## Colors

- **Mineral Light & Instrument Slate Dark:** Light mode pairs `#f6f7f8` ground with pure `#ffffff` data frames and `#111b26` ink. Dark mode pairs `#0c1117` ground with `#121a22` data frames and `#e6edf3` ink.
- **Single Quantitative Accent:** Prussian teal (`#0b6661` light / `#4dc3b7` dark) marks focal plot points (`Pass@1`), timing ticks, and interactive links.
- **5-Band Heatmap Ramp:** Monochromatic teal-slate steps (`heat-0` through `heat-4`), always paired with the numeric pass rate and fraction (`passed/attempts`) so color never stands alone.

## Typography

- **Hierarchy via Scale & Hairlines:** System geometric sans at weights `400`, `500`, and `600` (headings `30px`, `18px`, `15px`) paired with `ui-monospace` (`12px`) for summary facts, schema metadata, and numeric cells.
- **Tabular Figures:** `font-variant-numeric: tabular-nums` enforced across all tables, summary facts, and chart readouts.
- **No Fake Emphasis:** Avoid bold-700/800 blocks; rely on hairline separators, clean whitespace, and `600` column headers.

## Layout

- **Max Width:** `1240px` (`77.5rem`) centered page frame with `24px` desktop / `16px` mobile gutters.
- **Document Spine:**
  1. **Header & Summary Ledger:** `h1` title + `1px`-framed `<dl class="facts">` ledger (`Attempts`, `Tasks`, `Categories`, `Models`, `Intervals`) + left-ruled methodological note.
  2. **Leaderboard:** Sortable `<table id="leaderboard-table">` inside keyboard-scrollable `role="region" tabindex="0"` wrapper (progressive-enhancement JS attaches `<button>` controls to `th[data-sort]` only when JS runs).
  3. **Pass@1 Bootstrap Intervals & Paired Comparisons:** Dot-and-whisker inline SVGs (`0%–100%` grid) followed by overlapping-pair statistical reading table.
  4. **Category Heatmap & Per-Task Matrix:** Two compact data tables with `5`-band color encoding + explicit counts.
  5. **Timing Distribution:** Shared-scale attempt rug plot (`<rect class="tick">`) with median and maximum durations.
  6. **Footer:** `1px` top-ruled monograph footer with schema provenance and clean links (`https://muhibkarim.me/` and `https://buymeacoffee.com/muhib.karim`).

## Elevation & Depth

Strictly flat (`0` box shadows, `0` gradients, `0` background washes). Hierarchy is established exclusively by `1px solid {colors.line}` grid hairlines and `{colors.surface}` vs `{colors.head}` tonal steps.

## Shapes

Architectural `4px` (`{rounded.xs}`) borders on table scroll frames, facts bar, and chart containers; square `0px` corners on interior table cells and heatmap bands.

## Motion & Micro-interaction

Zero ambient or load-time motion. Interactive hover states and table sort transitions keep timing crisp (`120ms ease-out`) and honor `prefers-reduced-motion: reduce`.

## Voice & Content Strategy

- Statistical precision without hype: distinguish mock offline demos from measured runs, surface `unknown` when providers omit token counts, and report paired bootstrap differences transparently (`differs` vs `no reliable difference`).
- Sentence case everywhere; no exclamation points, no decorative emojis.

## Components

- **`facts-bar`:** Horizontal `1px`-ruled summary strip rendering `Attempts`, `Tasks`, `Categories`, `Models`, and `Intervals` with tabular figures.
- **`data-table`:** Scroll-wrapped `<table>` with `<caption>`, `<th scope="col">` / `<th scope="row">`, subtle row hover tint, and `aria-sort` live announcement.
- **`whisker-plot` & `timing-ticks`:** Compact `400x20` inline SVGs with accessible `aria-label` descriptions matching exact numeric outputs.
- **`footer`:** Single-row `1px`-ruled footer stating schema version, self-contained status, and author/support text links (`https://muhibkarim.me/` and `https://buymeacoffee.com/muhib.karim`).

## Do's and Don'ts

### Do
- Keep `src/agent_eval/templates/report.html` 100% self-contained with CSP `default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'` and zero external assets (`src`, `<link>`, `url()`, `@import`).
- Maintain Jinja2 autoescaping with zero `|safe` or `innerHTML` escape hatches.
- Keep exact heading outline (`h1`, `h2`, `h3`) and all four accessible `<caption>` / `role="region"` tables intact.

### Don't
- Don't inject `img.shields.io` badge dumps or loosen CSP `img-src` in `.github/workflows/pages.yml`.
- Don't add remote fonts, external scripts, or decorative gradients.
- Don't replace progressive-enhancement sort headers with static unstyled links or `<button>` tags in raw HTML.
