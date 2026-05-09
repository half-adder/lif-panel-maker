# Per-series channel overrides Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a top-level `series:` map to `lif-figure.yaml` that overrides per-collection (and global) settings on a per-series basis, keyed by full series name.

**Architecture:** Strictly additive layer on top of the existing per-collection config. `Config` gets a `series: dict[str, dict]` field; `Config.resolve_for(collection_key, series_name)` applies the per-series block on top of the per-collection block. The CLI/YAML conflict-detection pass and unused-key warning extend to scan `cfg.series` alongside `cfg.collections`. `init` scaffolds a top-level `series:` block populated with outlier series whose channel count differs from their collection's modal count.

**Tech Stack:** Python 3.13, click, PyYAML, pytest. Use `uv run` for everything.

**Design reference:** `docs/plans/2026-05-08-per-series-channels-design.md`.

**Working directory:** This plan executes inside the worktree at `/Users/sean/code/lif-panel-maker/.worktrees/per-series-channels` on branch `feature/per-series-channels`. Baseline at start: 125 tests passing.

---

## Task 1: `Config.series` field exists and parses from YAML

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing tests**

Append to `tests/test_config.py`:

```python
def test_config_series_default_empty():
    assert Config().series == {}


def test_load_config_parses_series_block(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        'series:\n'
        '  "1/Series003":\n'
        '    channels: "DAPI,ALFA,H4K20me1"\n'
        '  "Series010":\n'
        '    channels: "DAPI,ALFA,FLAG"\n'
        '    background: "white"\n'
    )

    cfg = load_config(config_file)

    assert cfg.series == {
        "1/Series003": {"channels": "DAPI,ALFA,H4K20me1"},
        "Series010": {"channels": "DAPI,ALFA,FLAG", "background": "white"},
    }


def test_load_config_rejects_non_mapping_series(tmp_path):
    import pytest
    config_file = tmp_path / "config.yaml"
    config_file.write_text("series:\n  - just_a_list\n")
    with pytest.raises(ValueError, match="series.*mapping"):
        load_config(config_file)
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_config.py::test_config_series_default_empty tests/test_config.py::test_load_config_parses_series_block tests/test_config.py::test_load_config_rejects_non_mapping_series -v`

Expected: 3 failures (`AttributeError: 'Config' has no attribute 'series'` on first; KeyError or assertion on others).

**Step 3: Add the field and parser**

In `src/lif_figure/config.py`:

In the `Config` dataclass, add after `collections`:

```python
    series: dict[str, dict] = field(default_factory=dict)
```

Make sure to also pass it through in `Config.resolve_for`'s constructor call so `series` is carried unchanged on the returned Config (mirror how `collections` is carried).

In `load_config`, after the `collections_raw` block, add:

```python
    series_raw = data.get("series", {}) or {}
    if not isinstance(series_raw, dict):
        raise ValueError("'series' must be a mapping")
```

And pass `series=series_raw` to the `Config(...)` constructor at the bottom of `load_config`.

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py -v`
Expected: all green (existing + 3 new).

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: parse top-level series: block in config"
```

---

## Task 2: `Config.resolve_for` accepts a series name and applies the series block last

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing tests**

Append a new class to `tests/test_config.py` (next to `TestResolveFor`):

```python
class TestResolveForSeries:
    """resolve_for(collection_key, series_name) overlays the per-series block on
    top of the per-collection block."""

    def test_series_overrides_collection_channels(self):
        base = Config(
            channels=["DAPI", "Ch1", "Ch2"],
            collections={"1": {"channels": "DAPI,ALFA,FLAG"}},
            series={"1/Series003": {"channels": "DAPI,ALFA,H4K20me1"}},
        )
        resolved = base.resolve_for("1", "1/Series003")
        assert resolved.channels == ["DAPI", "ALFA", "H4K20me1"]

    def test_series_falls_through_to_collection_when_unset(self):
        base = Config(
            channels=["DAPI", "Ch1", "Ch2"],
            collections={"1": {"channels": "DAPI,ALFA,FLAG", "background": "black"}},
            series={"1/Series003": {"background": "white"}},
        )
        resolved = base.resolve_for("1", "1/Series003")
        # channels falls through from collection; background overridden by series.
        assert resolved.channels == ["DAPI", "ALFA", "FLAG"]
        assert resolved.background == "white"

    def test_color_overrides_dict_union_across_layers(self):
        base = Config(
            color_overrides={"DAPI": "cyan"},
            collections={"1": {"colors": {"ALFA": "magenta"}}},
            series={"1/S1": {"colors": {"FLAG": "yellow", "ALFA": "orange"}}},
        )
        resolved = base.resolve_for("1", "1/S1")
        assert resolved.color_overrides == {
            "DAPI": "cyan",       # from base
            "ALFA": "orange",     # series wins over collection
            "FLAG": "yellow",     # added by series
        }

    def test_unknown_series_falls_through_to_collection(self):
        base = Config(
            collections={"1": {"channels": "DAPI,ALFA"}},
            series={"1/OtherSeries": {"channels": "DAPI"}},
        )
        resolved = base.resolve_for("1", "1/Series003")
        assert resolved.channels == ["DAPI", "ALFA"]

    def test_bare_series_with_empty_collection(self):
        base = Config(
            collections={"": {"channels": "DAPI,Ch1"}},
            series={"Series010": {"channels": "DAPI,ALFA,FLAG"}},
        )
        resolved = base.resolve_for("", "Series010")
        assert resolved.channels == ["DAPI", "ALFA", "FLAG"]

    def test_resolve_does_not_mutate_base(self):
        base = Config(
            channels=["A"],
            collections={"1": {"channels": "X,Y"}},
            series={"1/S1": {"channels": "P,Q"}},
        )
        _ = base.resolve_for("1", "1/S1")
        assert base.channels == ["A"]

    def test_series_block_accepts_list_channels(self):
        base = Config(series={"1/S1": {"channels": ["DAPI", "ALFA"]}})
        assert base.resolve_for("1", "1/S1").channels == ["DAPI", "ALFA"]
```

Also: confirm the existing `TestResolveFor` tests still call `resolve_for` with one positional arg. After this task, `resolve_for` accepts an optional second arg defaulting to `None`, so old call sites keep working. Add one more existing-style test that pins this:

```python
def test_resolve_for_one_arg_still_works():
    base = Config(channels=["A"], collections={"1": {"channels": "X,Y"}})
    # Single-arg form (no series_name) means: skip the series-layer overlay.
    resolved = base.resolve_for("1")
    assert resolved.channels == ["X", "Y"]
```

Add this either inside `TestResolveFor` or at module level.

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_config.py -v`
Expected: ~7 new failures (NameError or signature mismatch on `resolve_for` two-arg call). Existing tests still pass.

**Step 3: Update `Config.resolve_for`**

In `src/lif_figure/config.py`, change the signature:

```python
def resolve_for(
    self,
    collection_key: str,
    series_name: Optional[str] = None,
) -> "Config":
```

Compute the per-series block:

```python
    sblock = self.series.get(series_name, {}) if series_name is not None else {}
    sblock = sblock or {}
```

Reuse the existing collection-block merge logic, then layer the series block on top. The cleanest factoring is an inner helper that takes a list of override blocks and folds them in order. A pragmatic approach (avoiding over-abstraction):

After computing the collection-merged values for `channels`, `color_overrides`, and `auto_contrast_percentiles`, repeat the same operations against `sblock`:

```python
    # Series-layer overlay
    if "channels" in sblock:
        raw = sblock["channels"]
        if isinstance(raw, str):
            channels = [c.strip() for c in raw.split(",") if c.strip()]
        elif isinstance(raw, list):
            channels = [str(c).strip() for c in raw]

    color_overrides = {**color_overrides, **(sblock.get("colors") or {})}

    if "auto_contrast_percentiles" in sblock:
        pct = sblock["auto_contrast_percentiles"]
        if isinstance(pct, list) and len(pct) == 2:
            auto_contrast_percentiles = (float(pct[0]), float(pct[1]))
```

Then in the final `Config(...)` constructor, replace `block.get("dpi", self.dpi)` with `sblock.get("dpi", block.get("dpi", self.dpi))`, and likewise for `font_size`, `scale_bar_height`, `background`, `zstack`, `per_slice_norm`, `show_metadata`. Carry `self.series` through unchanged in the constructor (alongside `collections=self.collections`).

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py -v`
Expected: all green.

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: layer per-series block on top of per-collection in resolve_for"
```

---

## Task 3: CLI passes the series name through `resolve_series_config`

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

Append to `tests/test_cli.py` a test that proves a per-series channel override wins over the collection's default. Use the existing CliRunner pattern (mirror nearby tests). This is an integration test that runs the figures command against a fake LIF; if existing tests stub `list_series`/`read_series` via monkeypatching, follow that style.

If the existing pattern is to mock via monkeypatch on `cli.list_series` and `cli.read_series`, use:

```python
def test_per_series_channels_overrides_collection(tmp_path, monkeypatch):
    """A series block in YAML overrides the collection's channels for that series."""
    import numpy as np
    from lif_figure import cli
    from click.testing import CliRunner

    lif = tmp_path / "exp.lif"
    lif.touch()
    cfg_path = tmp_path / "lif-figure.yaml"
    cfg_path.write_text(
        'collections:\n'
        '  "1":\n'
        '    channels: "DAPI,ALFA,FLAG"\n'
        'series:\n'
        '  "1/S2":\n'
        '    channels: "DAPI,ALFA,H4K20me1"\n'
    )

    monkeypatch.setattr(cli, "list_series", lambda p: ["1/S1", "1/S2"])
    # Both series have 3 channels.
    fake_data = np.zeros((3, 16, 16), dtype=np.uint16)
    monkeypatch.setattr(
        cli, "read_series",
        lambda path, name, zstack: (fake_data, 1.0, None),
    )
    captured: list[list[str]] = []

    real_build = cli.build_figure
    def spy_build(data, channel_names, *args, **kwargs):
        captured.append(list(channel_names))
        return real_build(data, channel_names, *args, **kwargs)
    monkeypatch.setattr(cli, "build_figure", spy_build)

    runner = CliRunner()
    result = runner.invoke(main, [str(lif)])
    assert result.exit_code == 0, result.output
    # First series uses collection default; second uses series override.
    assert captured[0] == ["DAPI", "ALFA", "FLAG"]
    assert captured[1] == ["DAPI", "ALFA", "H4K20me1"]
```

If the pattern in `tests/test_cli.py` differs, adapt; the principle is: invoke the CLI end-to-end with a YAML containing both blocks, capture the channel names handed to `build_figure`, and assert the per-series override won.

**Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_cli.py::test_per_series_channels_overrides_collection -v`
Expected: FAIL — both series should currently get the collection's `["DAPI", "ALFA", "FLAG"]`, since `resolve_series_config` does not consult `cfg.series`.

**Step 3: Update `resolve_series_config` to pass the series name**

In `src/lif_figure/cli.py`, change `resolve_series_config`:

```python
def resolve_series_config(
    base: Config,
    series_name: str,
    cli_overrides: dict,
) -> Config:
    return base.resolve_for(collection_key(series_name), series_name)
```

(The body changes to pass `series_name` as the second arg.)

The call site in the per-series loop already passes `series_name`, so no further change there.

Also update the SKIP message to name the series, not just the collection. Replace:

```python
click.echo(
    f" [SKIP: no channels configured for collection "
    f"'{collection_key(series_name)}']"
)
```

with:

```python
click.echo(
    f" [SKIP: no channels configured for series '{series_name}']"
)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: all green. The new test passes; any existing test that asserts the old SKIP wording must be updated to match the new message (search for "no channels configured for collection" in the test file and adjust).

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: thread series name through resolve_series_config"
```

---

## Task 4: CLI/YAML conflict detection extends to `series:` blocks

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing tests**

In `tests/test_cli.py`, find the existing tests for `detect_conflicts` (search for `detect_conflicts`) and add tests covering the series case. Two flavors:

```python
def test_detect_conflicts_flags_series_blocks():
    from lif_figure.cli import detect_conflicts
    cli_set = {"channels"}
    collections = {}
    series = {"1/S1": {"channels": "DAPI"}, "1/S2": {"channels": "DAPI,GFP"}}
    errors = detect_conflicts(cli_set, collections, series)
    assert len(errors) == 1
    msg = errors[0]
    assert "channels" in msg
    assert "1/S1" in msg
    assert "1/S2" in msg
    # Names the series-source side
    assert "series" in msg.lower()


def test_detect_conflicts_reports_collections_and_series_independently():
    from lif_figure.cli import detect_conflicts
    cli_set = {"channels"}
    collections = {"1": {"channels": "DAPI"}}
    series = {"2/S1": {"channels": "DAPI"}}
    errors = detect_conflicts(cli_set, collections, series)
    # One message names the collection conflict, another names the series conflict.
    joined = "\n".join(errors)
    assert "1" in joined and "2/S1" in joined
    assert "channels" in joined
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -v -k detect_conflicts`
Expected: TypeError on the new tests (`detect_conflicts` takes 2 args, got 3).

**Step 3: Extend `detect_conflicts`**

In `src/lif_figure/cli.py`:

```python
def detect_conflicts(
    cli_set: set[str],
    collections: dict[str, Any],
    series: dict[str, Any] | None = None,
) -> list[str]:
    """Return human-readable error lines, one per conflicting field/source."""
    series = series or {}
    errors = []
    for cli_name, block_field in _CONFLICT_FIELDS.items():
        if cli_name not in cli_set:
            continue
        coll_offenders = sorted(
            key for key, block in collections.items()
            if isinstance(block, dict) and block_field in block
        )
        if coll_offenders:
            errors.append(
                f"Field '{block_field}' is set both via --{cli_name.replace('_', '-')} "
                f"and in collections: {', '.join(repr(k) for k in coll_offenders)}. "
                f"Remove one source."
            )
        series_offenders = sorted(
            key for key, block in series.items()
            if isinstance(block, dict) and block_field in block
        )
        if series_offenders:
            errors.append(
                f"Field '{block_field}' is set both via --{cli_name.replace('_', '-')} "
                f"and in series: {', '.join(repr(k) for k in series_offenders)}. "
                f"Remove one source."
            )
    return errors
```

Update the call site in `figures()`:

```python
errors = detect_conflicts(cli_set, cfg.collections, cfg.series)
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: all green.

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: detect CLI/series-block conflicts alongside collection conflicts"
```

---

## Task 5: Unused-series-key warning

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

Search `tests/test_cli.py` for the existing `unused_collection_keys` test for shape. Add:

```python
def test_unused_series_keys_helper():
    from lif_figure.cli import unused_series_keys
    cfg = Config(series={
        "1/A": {"channels": "DAPI"},
        "1/B": {"channels": "DAPI"},
        "missing": {"channels": "DAPI"},
    })
    assert unused_series_keys(["1/A", "1/B", "1/C"], cfg) == ["missing"]


def test_cli_warns_on_unused_series_keys(tmp_path, monkeypatch):
    """A series key that matches no series in the LIF emits a warning."""
    import numpy as np
    from lif_figure import cli
    from click.testing import CliRunner

    lif = tmp_path / "exp.lif"
    lif.touch()
    cfg_path = tmp_path / "lif-figure.yaml"
    cfg_path.write_text(
        'collections:\n'
        '  "1":\n'
        '    channels: "DAPI,Ch1"\n'
        'series:\n'
        '  "1/Ghost":\n'
        '    channels: "DAPI,Other"\n'
    )

    monkeypatch.setattr(cli, "list_series", lambda p: ["1/Real"])
    fake_data = np.zeros((2, 8, 8), dtype=np.uint16)
    monkeypatch.setattr(cli, "read_series",
                       lambda path, name, zstack: (fake_data, 1.0, None))

    runner = CliRunner()
    result = runner.invoke(main, [str(lif)])
    assert result.exit_code == 0, result.output
    assert "1/Ghost" in result.output
    # The warning should mention "series" so users know which block is unused.
    assert "series" in result.output.lower()
```

(Import `Config` at top of test file if not already present.)

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -v -k "unused_series"`
Expected: NameError on `unused_series_keys` and a missing-output assertion.

**Step 3: Add the helper and call site**

In `src/lif_figure/cli.py`, add next to `unused_collection_keys`:

```python
def unused_series_keys(series_names: list[str], cfg: Config) -> list[str]:
    """Return sorted list of series keys defined in cfg.series but not present
    in series_names."""
    used = set(series_names)
    return sorted(k for k in cfg.series if k not in used)
```

In `figures()`, after the existing `unused_collection_keys` warning block:

```python
    unused_s = unused_series_keys(series_names, cfg)
    if unused_s:
        click.echo(
            f"Warning: series keys with no matching series: "
            f"{', '.join(repr(k) for k in unused_s)}",
            err=True,
        )
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: all green.

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: warn on unused series keys in config"
```

---

## Task 6: `init` emits per-series outliers when channel counts differ

**Files:**
- Modify: `src/lif_figure/init.py`
- Test: `tests/test_init.py`

**Step 1: Write the failing tests**

Append to `tests/test_init.py`:

```python
def test_scaffold_emits_outlier_series_block():
    """A collection with mixed channel counts gets a top-level series entry
    for the minority series with the right placeholder arity."""
    import yaml
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/A", 3),
            ("1/B", 3),
            ("1/C", 2),  # outlier
        ],
    )
    parsed = yaml.safe_load(yaml_text)
    assert parsed["collections"]["1"]["channels"] == "DAPI,Ch1,Ch2"
    assert "1/C" in parsed["series"]
    assert parsed["series"]["1/C"]["channels"] == "DAPI,Ch1"


def test_scaffold_outlier_block_only_lists_outliers():
    """Modal-count series do not appear in the series block."""
    import yaml
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/A", 3), ("1/B", 3), ("1/C", 2),
        ],
    )
    parsed = yaml.safe_load(yaml_text)
    assert "1/A" not in (parsed.get("series") or {})
    assert "1/B" not in (parsed.get("series") or {})


def test_scaffold_two_outliers_with_different_counts():
    import yaml
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/A", 3), ("1/B", 3), ("1/C", 3),
            ("1/D", 2),
            ("1/E", 4),
        ],
    )
    parsed = yaml.safe_load(yaml_text)
    assert parsed["series"]["1/D"]["channels"] == "DAPI,Ch1"
    assert parsed["series"]["1/E"]["channels"] == "DAPI,Ch1,Ch2,Ch3"


def test_scaffold_no_outliers_emits_empty_series_block_hint():
    """When every collection's series share a count, scaffold still emits a
    `series:` block with a hint comment so users have an obvious place to add
    label-only overrides."""
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[("1/A", 3), ("1/B", 3)],
    )
    # The block exists (commented hint OK) and parses without a series mapping
    # required.
    assert "series:" in yaml_text
    # No outlier entries.
    import yaml
    parsed = yaml.safe_load(yaml_text)
    assert not (parsed.get("series") or {})


def test_scaffold_bare_outlier_uses_basename_key():
    """Bare series outliers key by their bare name (no '/' prefix)."""
    import yaml
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[("S1", 3), ("S2", 3), ("S3", 2)],
    )
    parsed = yaml.safe_load(yaml_text)
    assert parsed["series"]["S3"]["channels"] == "DAPI,Ch1"
```

**Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_init.py -v -k scaffold`
Expected: failures on the new tests; existing 14 still pass.

**Step 3: Extend `scaffold_yaml`**

In `src/lif_figure/init.py`, after the `for key, members in grouped.items():` loop, build and emit the series block.

```python
    # Per-series outliers: any series whose channel count differs from its
    # collection's modal count.
    outliers: list[tuple[str, int]] = []
    for key, members in grouped.items():
        counts = [c for _, c in members]
        modal = Counter(counts).most_common(1)[0][0]
        for name, count in members:
            if count != modal:
                outliers.append((name, count))

    lines.append("")
    if outliers:
        lines.append("series:  # per-series overrides; keys are full series names")
        for name, count in outliers:
            placeholder = _placeholder_channels(count)
            owning = _collection_key(name) or '""'
            modal = Counter(c for _, c in grouped[_collection_key(name)]).most_common(1)[0][0]
            lines.append(
                f'  {json.dumps(name)}:  '
                f'# {count} channels (collection {owning} modal is {modal})'
            )
            lines.append(f'    channels: "{placeholder}"  # TODO: rename')
    else:
        lines.append("# series:  # add per-series overrides here, keyed by full series name")
        lines.append("#   \"1/Series003\":")
        lines.append("#     channels: \"DAPI,ALFA,H4K20me1\"")
```

**Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_init.py -v`
Expected: all green.

**Step 5: Commit**

```bash
git add src/lif_figure/init.py tests/test_init.py
git commit -m "feat: scaffold per-series outliers in init"
```

---

## Task 7: README + CHANGELOG

**Files:**
- Modify: `README.md`
- Modify: `CHANGELOG.md`

**Step 1: Update README**

Find the per-collection section in `README.md` (search for `collections:`). Add a sibling subsection documenting `series:` with this content:

````markdown
### Per-series overrides

For series that diverge from their collection's defaults (different channel
counts, or different antibody labels at the same channel index), add a
top-level `series:` map keyed by the full series name as it appears in the
LIF:

```yaml
collections:
  "1":
    channels: "DAPI,ALFA,FLAG"

series:
  "1/Series003":
    channels: "DAPI,ALFA,H4K20me1"
  "Series010":            # bare series at LIF root
    channels: "DAPI,ALFA,FLAG"
    colors:
      FLAG: "yellow"
```

The series block applies on top of the collection block, field-by-field.
`init` automatically scaffolds entries for series whose channel count
differs from their collection's modal count.
````

**Step 2: Update CHANGELOG**

Add an `Unreleased` (or whatever convention the repo uses) entry:

```markdown
- Add per-series overrides via top-level `series:` map keyed by full series
  name. Applied after the per-collection block; `colors` dict-unions across
  layers. CLI/YAML conflict detection and unused-key warnings extend to the
  series block. `init` scaffolds entries for series whose channel count
  differs from their collection's modal count.
```

(Match existing CHANGELOG style; `git log` for prior wording.)

**Step 3: Run the whole suite as a sanity check**

Run: `uv run pytest`
Expected: all green.

**Step 4: Commit**

```bash
git add README.md CHANGELOG.md
git commit -m "docs: per-series overrides in README and CHANGELOG"
```

---

## Task 8: Final verification

**Files:**
- None modified.

**Step 1: Run the whole suite**

Run: `uv run pytest -v`
Expected: ~140+ tests, all green.

**Step 2: Run ruff**

Run: `uv run ruff check src tests`
Expected: clean.

**Step 3: Smoke-test `init`**

If a fixture LIF is available under `tests/fixtures/`, run:

```bash
uv run lif-figure init tests/fixtures/<some>.lif -o /tmp/out.yaml --force
cat /tmp/out.yaml
```

Confirm the output has a `series:` block (either populated outliers or the
hint comment).

**Step 4: Report ready**

Worktree is at `/Users/sean/code/lif-panel-maker/.worktrees/per-series-channels` on branch `feature/per-series-channels`. Ready for review/merge per superpowers:finishing-a-development-branch.
