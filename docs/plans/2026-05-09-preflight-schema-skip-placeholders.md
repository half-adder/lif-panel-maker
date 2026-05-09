# Pre-flight validation, schema, and skip-with-placeholder pipeline

> **For Claude (next session):** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task-by-task. Work happens on `feature/streaming-max` (continue, do not branch off). All paths in this plan are absolute or relative to the repo root.

**Goal:** Replace the current "barrel through and silently skip" behavior with a fail-fast pre-flight pipeline. Bad config aborts the run with clear ERROR/FIX tables. Per-series problems become hard errors by default; `--keep-going` opts back into skipping with a placeholder file per series and a top-level summary.

**Architecture:** Two-phase pre-flight (schema validation via pydantic v2, then data-vs-config checks against `lif.image_list`) runs after CLI parsing and before any rendering. Failures aggregate into a tabulate-formatted grid table (Series / Error / Fix). Memory-budget skips remain skips by design; everything else aborts unless `--keep-going`. When skipping, write `<series>.skipped.txt` (prose + YAML separated by `---`) where the PDF would have gone, deleting any stale PDF. End-of-run write `figures/skipped.txt` summary table iff anything skipped.

**Tech Stack:**
- Python 3.13, uv, ruff, ty
- New deps: `pydantic>=2`, `tabulate`
- Click for CLI, matplotlib for rendering, readlif for LIF I/O, psutil for RAM check (existing)

---

## Branch state at handoff

- Current branch: `feature/streaming-max` (worktree: `.worktrees/streaming-max`)
- Recent commits (newest first):
  - `c61c93a` fix(cli): wire per-collection/per-series overrides through to read_series (closes lif-32o, this session)
  - `1a4574e` docs: streaming max + memory budget in README and CHANGELOG
  - `434dd62` refactor: tighten budget check, validate fraction, consolidate stubs
  - `b2a2cf2` feat: skip series exceeding memory budget
  - `200216e` feat: --max-memory-fraction CLI flag
  - `f4caf66` feat: add max_memory_fraction config field
- Tests: 171 passing (167 baseline + 4 new for lif-32o).
- ty diagnostics: 5 pre-existing (matplotlib stub overload mismatches + one unused param at `cli.py:190`). Not introduced by this work.
- ruff: clean.
- This plan continues on the same branch (decision recorded in `<settled-decisions>`).

---

## Settled decisions (do not relitigate)

1. **Schema implementation:** pydantic v2. Convert `Config` dataclass → `BaseModel` with `model_config = ConfigDict(extra='forbid')`. Nested `CollectionBlock` and `SeriesBlock` models with the same shape. Use `model_fields_set` instead of `"key" in block` for the "was set" detection in `resolve_for`.
2. **Unknown-key handling:** strict everywhere. Top-level, collection blocks, series blocks all reject unknowns. Pydantic's `extra='forbid'` does this by default; we wrap the resulting `ValidationError` to add did-you-mean suggestions via `difflib.get_close_matches`.
3. **Pre-flight is a single pass before any rendering.** Aggregate all errors and report them as one block. No render-then-crash mid-loop.
4. **Memory-budget skips do NOT require `--keep-going`.** That's the feature's purpose. They produce a NOTICE table at pre-flight and a placeholder at render time.
5. **Hard error categories** (abort by default, skip with `--keep-going`):
   - `unknown_key`, `wrong_type`, `bad_value` (schema layer)
   - `no_channels_configured` (resolved `cfg.channels is None`)
   - `channel_count_mismatch` (configured arity ≠ `info["channels"]`)
   - `render_exception` (catch-all in render loop)
6. **Single coarse `--keep-going` flag.** No per-category granularity.
7. **Placeholder file path:** `output_path / series_to_path(series_name).with_suffix(".skipped.txt")`. Same for max/rows/frames modes. For frames mode, no subdirectory is created.
8. **Placeholder file format:** prose on top, `---` separator, YAML below with stable structured fields (`reason_code`, `series`, `zstack_mode`, `predicted_bytes`, `budget_bytes`, `max_memory_fraction`, `timestamp`, etc. as appropriate per reason).
9. **Stale PDF cleanup:** when writing a placeholder, delete any pre-existing PDF (or directory for frames mode) at the would-be output path. Atomic per-series state.
10. **End-of-run summary:** `figures/skipped.txt` written iff at least one skip happened. Rewritten every run. Deleted at run start to avoid stale state.
11. **Table format:** `tabulate(rows, headers=..., tablefmt="grid")`, target ~160 cols via `maxcolwidths`. Same shape (Series / Error-or-Notice / Fix) for: schema errors, pre-flight errors, pre-flight memory notices, end-of-run summary file, placeholder files (when listed in summary).
12. **Branch strategy:** continue on `feature/streaming-max`. User is the only contributor; simpler git wins over stacked-branch isolation.
13. **lif-rgt is deferred.** It's blocked on the streaming-max → main merge because it touches parity-tested `read_series` internals. Note + label on the issue.

---

## Open questions (none blocking)

The design is settled. The executor should NOT need to ask the user clarifying questions before starting Task 1. If the executor finds an architectural surprise during implementation, surface it via the brainstorming skill before writing code.

---

## Critical context for the executor

- **Working directory:** `/Users/sean/code/lif-panel-maker/.worktrees/streaming-max`. Stay there. Do NOT `cd` to the main worktree.
- **Bug-fixing workflow (per `~/.claude/CLAUDE.md`):** write a failing test first; use TDD throughout.
- **Python tooling:** `uv` for everything. Never `pip` or `python` directly. `uv run pytest`, `uv run ruff check`, `uvx ty check src` for type checking.
- **No em-dashes** in any text (per global writing style).
- **Test patterns:** see `tests/test_integration.py` for the existing mock-based pattern (patch `list_series`, `read_series`, `LifFile`, `extract_series_metadata`, optionally `compute_normalization_ranges`, `predict_series_bytes`). Reuse `mock_lif_file` and `mock_lif_data` fixtures.
- **`predict_series_bytes(info, zstack_mode)`** is at `src/lif_figure/reader.py:281`. It needs `info["dims"].z` and `info["channels"]`; defaults bit_depth to 16 if absent. Mock with a `MagicMock(z=N)` for the dims attribute.
- **`info_by_name`** is built in `cli.py:475-478`. Reuse it for pre-flight; do not build a second name→info map.
- **`series_to_path`** maps series names with `/` separators to subdirectories. Use it for placeholder paths.
- **`resolve_series_config`** in `cli.py:41` returns a resolved `Config` per series. Reuse for pre-flight.
- **DefaultGroup:** `lif-figure <lif>` routes to the `figures` subcommand. The `init` subcommand is unaffected by this work.
- **Conflict detection:** `_CONFLICT_FIELDS` and `detect_conflicts` at `cli.py:53-94` already abort on CLI/YAML conflicts. Pre-flight runs *after* this.
- **CHANGELOG:** add an entry per feature. The existing pattern is concise (1-2 lines per change).

---

## Beads issues to create at session start

If not already created (the handoff session creates them), the executor should `bd ready` to find these. Order roughly matches dependency order:

1. **Epic** — Pre-flight validation + schema + skip-with-placeholder pipeline
2. `feat`: pydantic v2 migration of Config (`extra='forbid'`)
3. `feat`: shared ERROR/FIX table formatter using tabulate
4. `feat`: data-vs-config pre-flight pass
5. `feat`: `--keep-going` CLI flag
6. `feat`: `<series>.skipped.txt` placeholder writer (prose + YAML)
7. `feat`: `figures/skipped.txt` summary writer
8. `chore`: stale PDF cleanup on placeholder write
9. `test`: integration test suite for all skip scenarios

Dependencies: 3-9 depend on 2. 5 depends on 4. 6 depends on 5. 7 depends on 6. 8 depends on 6. 9 depends on 7 and 8.

---

## Tasks

### Task 1: Pydantic v2 migration of Config

**Files:**
- Modify: `src/lif_figure/config.py` (entire file)
- Modify: `pyproject.toml` (add `pydantic>=2`)
- Modify: `tests/test_config.py` (update assertions where dataclass-specific behavior changed)

**Step 1: Add pydantic dep.**
```
uv add 'pydantic>=2'
```
Verify it lands in `[project.dependencies]` of `pyproject.toml`.

**Step 2: Write failing test for `extra='forbid'`.**
Add to `tests/test_config.py`:
```python
def test_unknown_top_level_key_rejected(tmp_path):
    cfg_path = tmp_path / "lif-figure.yaml"
    cfg_path.write_text("chanels: [DAPI]\n")  # typo
    with pytest.raises(Exception) as exc:
        load_config(cfg_path)
    assert "chanels" in str(exc.value)
```

Run: `uv run pytest tests/test_config.py::test_unknown_top_level_key_rejected -v`
Expected: FAIL (currently silent ignore).

**Step 3: Convert Config to BaseModel.**
- Define `CollectionBlock(BaseModel)` and `SeriesBlock(BaseModel)` with all fields that can appear in a per-collection or per-series block (channels, colors, dpi, font_size, scale_bar_height, background, auto_contrast_percentiles, zstack, per_slice_norm, show_metadata). All Optional with None defaults.
- Convert `Config` to `BaseModel` with `model_config = ConfigDict(extra='forbid', arbitrary_types_allowed=False)`. Type `collections: dict[str, CollectionBlock]`, `series: dict[str, SeriesBlock]`.
- Move the existing string-vs-list channel coercion into a `@field_validator('channels', mode='before')` on `Config`, `CollectionBlock`, and `SeriesBlock`.
- Move `_validated_memory_fraction` into a `@field_validator` on the `max_memory_fraction` field.
- Replace `resolve_for`'s `"key" in block` checks with `key in collection_model.model_fields_set`.
- Keep `get_color` as a method.

**Step 4: Update `load_config`.**
```python
def load_config(config_path: Optional[Path]) -> Config:
    if config_path is None or not config_path.exists():
        return Config()
    with open(config_path) as f:
        data = yaml.safe_load(f) or {}
    return Config.model_validate(data)
```
The caller (cli.py) catches `ValidationError` and routes it to the table formatter (Task 2).

**Step 5: Run all tests.**
```
uv run pytest -q
uv run ruff check src tests
uvx ty check src
```
Expected: all pass except the new test from Step 2 now passes too. Pre-existing matplotlib ty diagnostics still present (ignore).

**Step 6: Commit.**
```
git add pyproject.toml uv.lock src/lif_figure/config.py tests/test_config.py
git commit -m "feat(config): migrate Config to pydantic v2 with extra='forbid'"
```

**Success criteria:**
- All existing test cases still pass (resolve_for behavior preserved)
- Unknown top-level keys raise `ValidationError`
- Unknown keys inside collection or series blocks raise `ValidationError`
- Wrong types (e.g. `per_slice_norm: "yes"`) raise `ValidationError`
- The CLI integration tests still pass (load_config still returns a usable Config)

---

### Task 2: Shared ERROR/FIX table formatter

**Files:**
- Create: `src/lif_figure/skip_report.py`
- Create: `tests/test_skip_report.py`
- Modify: `pyproject.toml` (add `tabulate`)

**Step 1: Add tabulate dep.**
```
uv add tabulate
```

**Step 2: Define the data shape.**
In `src/lif_figure/skip_report.py`:
```python
from dataclasses import dataclass
from typing import Literal

ReasonCode = Literal[
    "unknown_key", "wrong_type", "bad_value",
    "no_channels_configured", "channel_count_mismatch",
    "memory_budget", "render_exception",
]

@dataclass
class SkipEntry:
    series: str          # may be "" for top-level schema errors
    reason_code: ReasonCode
    error: str           # human prose, what went wrong
    fix: str             # human prose, how to fix
    structured: dict     # YAML-serializable details for placeholder
```

**Step 3: Write failing tests for `format_table`.**
Add to `tests/test_skip_report.py`:
```python
def test_format_table_grid_three_rows():
    rows = [
        SkipEntry("expA/Sample 1", "no_channels_configured",
                  "No channels configured for collection 'expA'.",
                  "Add channels: under collections.expA.", {}),
        SkipEntry("expA/Sample 7", "channel_count_mismatch",
                  "Configured 3 channels, data has 4.",
                  "Correct collections.expA.channels.", {}),
    ]
    table = format_table(rows, header_label="Error")
    assert "Series" in table
    assert "Error" in table
    assert "Fix" in table
    assert "expA/Sample 1" in table
    assert "│" in table  # grid format vertical separator
```

Run: expected FAIL (function not defined).

**Step 4: Implement `format_table`.**
```python
import textwrap
from tabulate import tabulate

def format_table(rows, *, header_label: str = "Error",
                 col_widths=(20, 50, 70)) -> str:
    table_rows = [
        [
            r.series or "(top-level)",
            "\n".join(textwrap.wrap(r.error, col_widths[1]) or [""]),
            "\n".join(textwrap.wrap(r.fix, col_widths[2]) or [""]),
        ]
        for r in rows
    ]
    return tabulate(
        table_rows,
        headers=["Series", header_label, "Fix"],
        tablefmt="grid",
        maxcolwidths=list(col_widths),
    )
```

**Step 5: Add tests for empty input, single row, very long error text wrapping.**

**Step 6: Run tests, lint, type-check, commit.**
```
uv run pytest -q
git add src/lif_figure/skip_report.py tests/test_skip_report.py pyproject.toml uv.lock
git commit -m "feat: shared ERROR/FIX table formatter for skip reports"
```

**Success criteria:**
- `format_table([])` returns an empty-but-valid table or empty string
- Long text wraps correctly
- `header_label` parameter switches "Error" / "Notice" header
- Same shape used by all callers downstream

---

### Task 3: Schema error → table formatter integration

**Files:**
- Modify: `src/lif_figure/skip_report.py` (add `from_validation_error`)
- Modify: `src/lif_figure/cli.py` (catch `ValidationError`, format, exit)
- Create: tests in `tests/test_skip_report.py` and `tests/test_integration.py`

**Step 1: Map pydantic ValidationError to SkipEntry list.**
Pydantic's `ValidationError.errors()` returns dicts with `loc`, `msg`, `type`, `input`. Map to:
- `unknown_key` (type == 'extra_forbidden') → fix suggests did-you-mean via `difflib.get_close_matches` against the model's field names
- `wrong_type` (type starts with 'type_error' or 'value_error') → fix names the expected type
- `bad_value` (everything else) → fix repeats the message

**Step 2: TDD as in Task 2.** Write failing tests first.

**Step 3: Wire in cli.py.**
After `load_config`, wrap in try/except. On `ValidationError`:
```python
entries = skip_report.from_validation_error(e, cfg_path)
click.echo(f"Schema error: {len(entries)} problems in {cfg_path}.", err=True)
click.echo(skip_report.format_table(entries, header_label="Error"), err=True)
sys.exit(1)
```

**Step 4: Integration test.** YAML with `chanels:` typo → exit code 1, table contains "did you mean 'channels'?" suggestion.

**Step 5: Run, lint, type-check, commit.**

**Success criteria:**
- Typos surface as `unknown_key` with did-you-mean suggestions
- Wrong types surface with the expected type in the fix
- The error table renders correctly even with deeply-nested errors (e.g. `collections.expA.zstack`)
- `--keep-going` does NOT bypass schema errors

---

### Task 4: Data-vs-config pre-flight pass

**Files:**
- Create: `src/lif_figure/preflight.py`
- Create: `tests/test_preflight.py`
- Modify: `src/lif_figure/cli.py` (call preflight, route results)

**Step 1: Define the function shape.**
```python
def run_preflight(
    cfg: Config,
    info_by_name: dict[str, dict],
    series_names: list[str],
    cli_zstack: str,
    cli_per_slice_norm: bool,
    cli_show_metadata: bool,
    cli_max_memory_fraction: float | None,
) -> tuple[list[SkipEntry], list[SkipEntry]]:
    """Returns (hard_errors, mem_skips)."""
```

**Step 2: TDD - write failing tests first** for each reason_code:
- `no_channels_configured`
- `channel_count_mismatch`
- `memory_budget`

Each test constructs a Config + a synthetic info_by_name and asserts the right SkipEntry comes out. Mock `psutil.virtual_memory` for memory_budget tests.

**Step 3: Implement.** Walk `series_names`, for each:
- Resolve series_cfg via `resolve_series_config(cfg, name)`
- Determine `eff_zstack` (same logic as render loop in cli.py)
- If `series_cfg.channels is None` → `no_channels_configured`
- Else if `info["channels"] != len(series_cfg.channels)` → `channel_count_mismatch`
- Else if `predict_series_bytes(info, eff_zstack) > budget` → `memory_budget`
- For each, construct a SkipEntry with prose error, prose fix, and structured dict

**Step 4: Wire in cli.py.**
```python
hard_errors, mem_skips = run_preflight(...)
if hard_errors and not keep_going:
    click.echo(format_table(hard_errors, header_label="Error"), err=True)
    sys.exit(1)
if mem_skips:
    click.echo(format_table(mem_skips, header_label="Notice"))
# Pass hard_errors and mem_skips into the render loop so it knows which
# series to skip with placeholders.
```

**Step 5: Run, lint, type-check, commit.**

**Success criteria:**
- Pre-flight runs before ANY series renders
- All errors aggregate into one report (not "first error wins")
- Memory-budget skips never block the run
- `info_by_name.get(name)` returning None is handled (warn, skip the budget check, continue)

---

### Task 5: `--keep-going` CLI flag

**Files:**
- Modify: `src/lif_figure/cli.py` (add Click option, route through preflight)
- Modify: `tests/test_integration.py` (test both modes)

**Step 1: Add Click option.**
```python
@click.option(
    "--keep-going",
    is_flag=True,
    default=False,
    help="On per-series errors (no channels, channel mismatch, render "
         "exception), skip the series with a placeholder file instead "
         "of aborting the run. Memory-budget skips happen regardless.",
)
```

**Step 2: TDD.**
Test 1: pre-flight error + no `--keep-going` → exit 1, no PDFs, no placeholders.
Test 2: pre-flight error + `--keep-going` → exit 0, table printed, placeholders written for failures, PDFs for successes.

**Step 3: Implement** the routing logic in cli.py based on the flag.

**Step 4: Run, lint, type-check, commit.**

**Success criteria:**
- Flag is documented in `--help`
- Behavior matches design table in this plan

---

### Task 6: `<series>.skipped.txt` placeholder writer

**Files:**
- Modify: `src/lif_figure/skip_report.py` (add `write_placeholder`)
- Modify: `src/lif_figure/cli.py` (call from render loop)
- Tests in `tests/test_skip_report.py` and `tests/test_integration.py`

**Step 1: TDD.**
```python
def test_write_placeholder_round_trip(tmp_path):
    entry = SkipEntry(
        "expA/Sample 12", "memory_budget",
        "Predicted 12.4 GB exceeds 75% of 10.2 GB available RAM.",
        "Re-run with --max-memory-fraction 0.95 or set zstack: max.",
        {"predicted_bytes": 12_400_000_000, "budget_bytes": 7_650_000_000,
         "max_memory_fraction": 0.75, "zstack_mode": "rows"},
    )
    out = tmp_path / "Sample 12.skipped.txt"
    write_placeholder(out, entry)
    text = out.read_text()
    prose, _, yaml_part = text.partition("\n---\n")
    assert "Predicted 12.4 GB" in prose
    assert "Re-run with" in prose
    parsed = yaml.safe_load(yaml_part)
    assert parsed["reason_code"] == "memory_budget"
    assert parsed["series"] == "expA/Sample 12"
    assert parsed["predicted_bytes"] == 12_400_000_000
```

**Step 2: Implement.**
```python
import yaml as _yaml
from datetime import datetime, timezone

def write_placeholder(path: Path, entry: SkipEntry) -> None:
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    structured = {
        "reason_code": entry.reason_code,
        "series": entry.series,
        "timestamp": timestamp,
        **entry.structured,
    }
    text = (
        f"Skipped: {entry.error}\n\n"
        f"Fix:\n  {entry.fix}\n\n"
        "---\n"
        f"{_yaml.safe_dump(structured, sort_keys=False)}"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
```

**Step 3: Wire in render loop.**
For each pre-flighted skip and for any caught render exception (when `--keep-going`), compute the placeholder path:
```python
placeholder_path = output_path / series_to_path(name).with_suffix(".skipped.txt")
write_placeholder(placeholder_path, entry)
```

**Step 4: Run, lint, type-check, commit.**

**Success criteria:**
- Round-trip works (Step 1 test)
- Path correctly mirrors PDF location for max/rows/frames modes
- Parent directory created if needed

---

### Task 7: `figures/skipped.txt` summary writer

**Files:**
- Modify: `src/lif_figure/skip_report.py` (add `write_summary`)
- Modify: `src/lif_figure/cli.py` (call after render loop)
- Tests

**Step 1: TDD** for `write_summary(output_dir, entries)`.

**Step 2: Implement.**
```python
def write_summary(output_dir: Path, entries: list[SkipEntry]) -> None:
    summary_path = output_dir / "skipped.txt"
    if not entries:
        summary_path.unlink(missing_ok=True)
        return
    header = f"Skipped {len(entries)} series.\n\n"
    table = format_table(
        [SkipEntry(e.series, e.reason_code,
                   _short_detail(e), "see <series>.skipped.txt", {})
         for e in entries],
        header_label="Reason",
    )
    footer = "\nFor per-series remedies, see <series>.skipped.txt next to each entry.\n"
    summary_path.write_text(header + table + footer)
```

**Step 3: Wire after render loop.** Call unconditionally with the accumulated list (empty list deletes any stale summary).

**Step 4: Run, lint, type-check, commit.**

**Success criteria:**
- File written when any skip occurred
- File deleted when re-run renders all series
- Format readable, columns aligned

---

### Task 8: Stale PDF cleanup on placeholder write

**Files:**
- Modify: `src/lif_figure/skip_report.py` (in `write_placeholder` or a wrapper)
- Tests

**Step 1: TDD.**
```python
def test_write_placeholder_removes_stale_pdf(tmp_path):
    pdf = tmp_path / "Sample 12.pdf"
    pdf.write_bytes(b"old data")
    placeholder = tmp_path / "Sample 12.skipped.txt"
    write_placeholder(placeholder, some_entry)
    assert not pdf.exists()
    assert placeholder.exists()
```

For frames mode (subdirectory):
```python
def test_write_placeholder_removes_stale_frames_dir(tmp_path):
    subdir = tmp_path / "Sample 12"
    subdir.mkdir()
    (subdir / "z00.pdf").write_bytes(b"old")
    placeholder = tmp_path / "Sample 12.skipped.txt"
    write_placeholder(placeholder, some_entry)
    assert not subdir.exists()
    assert placeholder.exists()
```

**Step 2: Implement.** In `write_placeholder`, before writing, compute the would-be PDF path and the would-be frames-dir path; delete whichever exists.
```python
pdf_path = path.with_suffix(".pdf")
if pdf_path.exists():
    pdf_path.unlink()
frames_dir = path.with_suffix("")
if frames_dir.is_dir():
    shutil.rmtree(frames_dir)
```

**Step 3: Run, lint, type-check, commit.**

**Success criteria:**
- Stale PDF removed
- Stale frames directory removed
- No interference if neither exists

---

### Task 9: Integration test suite

**Files:**
- Modify: `tests/test_integration.py` (add a section for the full pipeline)

**Scenarios to cover** (one test per row):

| Scenario | Setup | Expected |
|---|---|---|
| schema typo | YAML with `chanels:` | exit 1, schema table, no PDFs, no placeholders |
| schema typo + --keep-going | same | exit 1 (schema not bypassable) |
| no channels (config gap) | YAML with collection but no channels | exit 1, error table |
| no channels + --keep-going | same | exit 0, placeholder + PDFs for others |
| channel mismatch | YAML configs 3, data has 4 | exit 1, error table |
| channel mismatch + --keep-going | same | exit 0, placeholder |
| memory budget | mocked psutil to small RAM | exit 0, notice table, placeholder, PDFs for others |
| stale PDF cleanup | pre-create PDF, run with skip | PDF gone, placeholder present |
| summary file present | any skip | `figures/skipped.txt` written |
| summary file removed | re-run with full success | `figures/skipped.txt` absent |
| render exception | force `read_series` to raise | with --keep-going: placeholder; without: exit 1 |

**Step 1-N:** TDD each scenario.

**Step N+1: Run, lint, type-check.** Commit.

**Success criteria:** All scenarios green. Any future regression in this surface area gets caught.

---

## Validation gates

After every task:
```
uv run pytest -q
uv run ruff check src tests
uvx ty check src   # 5 pre-existing matplotlib diagnostics OK
```

After Task 9, run the full suite once more and update `CHANGELOG.md` with a single section for the pipeline (don't accumulate a separate entry per task).

---

## Out of scope

- Render-exception placeholders only get `reason: render_exception` + `traceback`. Not classified into nicer remedies.
- `unused_collection_keys` / `unused_series_keys` warnings stay as warnings (shared YAML across multiple LIFs is a real use case).
- The lif-rgt refactor (consolidate name-keyed lookup into `reader.info_for()`) stays deferred until streaming-max merges to main.
- Pre-flight does NOT prompt interactively. The `Report + ask` pre-flight option was rejected.

---

## Style notes for the executor

- No em-dashes anywhere. Period for new sentence, comma to continue.
- TDD per `~/.claude/CLAUDE.md`: write failing test first, then minimal implementation.
- One commit per task, not one big commit at the end.
- Update CHANGELOG.md once at the end of the epic, not per task.
- ruff and ty must be clean before each commit (matplotlib pre-existing diagnostics excepted).
- Keep CLI `--help` text accurate as flags are added.
