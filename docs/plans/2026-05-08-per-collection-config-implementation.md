# Per-collection config Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Allow any `lif-figure.yaml` field to be overridden per LIF collection (matched by exact collection path), add a `lif-figure init` subcommand that scaffolds the YAML from a LIF, and anchor default output paths to the LIF file's directory.

**Architecture:** `Config` gains a raw `collections: dict[str, dict]` field plus a `resolve_for(collection_key)` method that merges global config with the per-collection block. CLI flags become inputs to the base `Config`; before per-series processing, we validate that no field is set both via CLI and per-collection YAML. The CLI is restructured into a `click.Group` with a `DefaultGroup` shim so the existing positional invocation (`lif-figure file.lif ...`) still routes to figure generation while `lif-figure init file.lif` routes to the new scaffolder.

**Tech Stack:** Python 3.10+, Click 8, PyYAML, pytest, uv. Match existing project conventions (dataclasses, Click options, pytest CliRunner).

**Design doc:** `docs/plans/2026-05-08-per-collection-config-design.md`

---

## Conventions

- Always use `uv` (`uv run pytest ...`) — never bare `python`/`pip`.
- Each task is TDD: write failing test → run it (confirm fail) → minimal implementation → run (confirm pass) → commit.
- Run the full suite (`uv run pytest`) at least once per task before committing.
- Commit messages: `feat:` for new behavior, `refactor:` for restructuring, `test:` for test-only commits, `docs:` for docs.

---

## Task 1: Add `channels` field to `Config`

**Why:** Today channels live only on the CLI. To allow YAML/per-collection overrides, channels must be a `Config` field.

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
def test_config_channels_default_none():
    """Config.channels defaults to None (unset)."""
    assert Config().channels is None


def test_load_config_parses_channels(tmp_path):
    """load_config parses channels as comma-separated string -> list[str]."""
    config_file = tmp_path / "config.yaml"
    config_file.write_text('channels: "DAPI,GFP,mCherry"\n')

    cfg = load_config(config_file)

    assert cfg.channels == ["DAPI", "GFP", "mCherry"]


def test_load_config_parses_channels_list(tmp_path):
    """load_config also accepts channels as a YAML list."""
    config_file = tmp_path / "config.yaml"
    config_file.write_text("channels:\n  - DAPI\n  - GFP\n")

    cfg = load_config(config_file)

    assert cfg.channels == ["DAPI", "GFP"]
```

**Step 2: Run, verify fail**

```
uv run pytest tests/test_config.py::test_config_channels_default_none tests/test_config.py::test_load_config_parses_channels tests/test_config.py::test_load_config_parses_channels_list -v
```

Expected: FAIL — `Config` has no `channels` attribute.

**Step 3: Implement**

In `src/lif_figure/config.py`:

```python
@dataclass
class Config:
    # ... existing fields ...
    channels: Optional[list[str]] = None
```

And in `load_config`, after reading the YAML dict:

```python
channels_raw = data.get("channels")
if isinstance(channels_raw, str):
    channels = [c.strip() for c in channels_raw.split(",") if c.strip()]
elif isinstance(channels_raw, list):
    channels = [str(c).strip() for c in channels_raw]
else:
    channels = None
```

Pass `channels=channels` to the `Config(...)` constructor at the end.

**Step 4: Run, verify pass**

```
uv run pytest tests/test_config.py -v
```

Expected: PASS (all tests).

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: add channels field to Config"
```

---

## Task 2: Add `zstack`, `per_slice_norm`, `show_metadata` fields to `Config`

**Why:** These are currently CLI-only. Per-collection overrides need them on `Config` so the merge logic is uniform.

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing test**

Append:

```python
def test_config_overridable_fields_default_none():
    """Optional CLI/YAML overrides default to None on Config."""
    cfg = Config()
    assert cfg.zstack is None
    assert cfg.per_slice_norm is None
    assert cfg.show_metadata is None


def test_load_config_parses_overridable_fields(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        "zstack: max\n"
        "per_slice_norm: true\n"
        "show_metadata: false\n"
    )

    cfg = load_config(config_file)

    assert cfg.zstack == "max"
    assert cfg.per_slice_norm is True
    assert cfg.show_metadata is False
```

**Step 2: Run, verify fail**

```
uv run pytest tests/test_config.py -k overridable -v
```

Expected: FAIL — attributes don't exist.

**Step 3: Implement**

Add to `Config`:

```python
zstack: Optional[str] = None
per_slice_norm: Optional[bool] = None
show_metadata: Optional[bool] = None
```

In `load_config`, parse them with `data.get(...)` (no transformation needed).

**Step 4: Run, verify pass**

```
uv run pytest tests/test_config.py -v
```

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: add zstack, per_slice_norm, show_metadata to Config"
```

---

## Task 3: Add `collections` raw storage to `Config`

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing test**

```python
def test_config_collections_default_empty():
    assert Config().collections == {}


def test_load_config_parses_collections_block(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text(
        'collections:\n'
        '  "1":\n'
        '    channels: "DAPI,ALFA,H4K20me1"\n'
        '  "2":\n'
        '    channels: "DAPI,ALFA,FLAG"\n'
        '    background: "white"\n'
    )

    cfg = load_config(config_file)

    assert cfg.collections == {
        "1": {"channels": "DAPI,ALFA,H4K20me1"},
        "2": {"channels": "DAPI,ALFA,FLAG", "background": "white"},
    }
```

Note: per-collection blocks are stored RAW (channels stays a string here). Resolution in Task 4 normalizes them.

**Step 2: Run, verify fail**

**Step 3: Implement**

```python
collections: dict[str, dict] = field(default_factory=dict)
```

In `load_config`:

```python
collections_raw = data.get("collections", {}) or {}
if not isinstance(collections_raw, dict):
    raise ValueError("'collections' must be a mapping")
```

Pass `collections=collections_raw`.

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: parse collections block from YAML into Config"
```

---

## Task 4: Implement `Config.resolve_for(collection_key)`

**Why:** The merge step. Given a collection key, return a new `Config` with the per-collection block applied on top of `self`.

**Files:**
- Modify: `src/lif_figure/config.py`
- Test: `tests/test_config.py`

**Step 1: Write the failing tests**

```python
class TestResolveFor:
    """Config.resolve_for merges a per-collection block onto a base Config.

    Rules: per-collection wins per-field; color_overrides merges as a dict
    union (per-collection keys win); fields not set in the block fall
    through to the base."""

    def test_unknown_collection_returns_equivalent(self):
        base = Config(channels=["DAPI", "GFP"], background="black")
        resolved = base.resolve_for("missing-key")
        assert resolved.channels == ["DAPI", "GFP"]
        assert resolved.background == "black"

    def test_collection_overrides_channels(self):
        base = Config(
            channels=["DAPI", "Ch1", "Ch2"],
            collections={"1": {"channels": "DAPI,ALFA,H4K20me1"}},
        )
        resolved = base.resolve_for("1")
        assert resolved.channels == ["DAPI", "ALFA", "H4K20me1"]

    def test_collection_channels_accepts_list(self):
        base = Config(collections={"1": {"channels": ["DAPI", "ALFA"]}})
        assert base.resolve_for("1").channels == ["DAPI", "ALFA"]

    def test_collection_overrides_background(self):
        base = Config(background="black", collections={"1": {"background": "white"}})
        assert base.resolve_for("1").background == "white"

    def test_color_overrides_dict_union(self):
        base = Config(
            color_overrides={"DAPI": "cyan", "ALFA": "magenta"},
            collections={"1": {"colors": {"ALFA": "yellow", "FLAG": "orange"}}},
        )
        resolved = base.resolve_for("1")
        # DAPI inherited; ALFA overridden by collection; FLAG added by collection.
        assert resolved.color_overrides == {
            "DAPI": "cyan",
            "ALFA": "yellow",
            "FLAG": "orange",
        }

    def test_unset_fields_fall_through(self):
        base = Config(channels=["A", "B"], background="black",
                      collections={"1": {"background": "white"}})
        resolved = base.resolve_for("1")
        assert resolved.channels == ["A", "B"]  # not in collection block
        assert resolved.background == "white"

    def test_resolve_does_not_mutate_base(self):
        base = Config(channels=["A"], collections={"1": {"channels": "X,Y"}})
        _ = base.resolve_for("1")
        assert base.channels == ["A"]
```

**Step 2: Run, verify fail**

```
uv run pytest tests/test_config.py::TestResolveFor -v
```

Expected: FAIL — no `resolve_for` method.

**Step 3: Implement**

In `Config`:

```python
def resolve_for(self, collection_key: str) -> "Config":
    """Return a new Config with the per-collection block applied.

    Per-collection fields override base fields. ``color_overrides`` merges
    as a dict union with per-collection keys winning. Fields not set in
    the per-collection block fall through to the base."""
    block = self.collections.get(collection_key, {}) or {}

    channels = self.channels
    if "channels" in block:
        raw = block["channels"]
        if isinstance(raw, str):
            channels = [c.strip() for c in raw.split(",") if c.strip()]
        elif isinstance(raw, list):
            channels = [str(c).strip() for c in raw]

    color_overrides = {**self.color_overrides, **(block.get("colors") or {})}

    auto_contrast_percentiles = self.auto_contrast_percentiles
    if "auto_contrast_percentiles" in block:
        pct = block["auto_contrast_percentiles"]
        if isinstance(pct, list) and len(pct) == 2:
            auto_contrast_percentiles = (float(pct[0]), float(pct[1]))

    return Config(
        colors=list(self.colors),
        color_overrides=color_overrides,
        dpi=block.get("dpi", self.dpi),
        font_size=block.get("font_size", self.font_size),
        scale_bar_height=block.get("scale_bar_height", self.scale_bar_height),
        background=block.get("background", self.background),
        auto_contrast_percentiles=auto_contrast_percentiles,
        channels=channels,
        zstack=block.get("zstack", self.zstack),
        per_slice_norm=block.get("per_slice_norm", self.per_slice_norm),
        show_metadata=block.get("show_metadata", self.show_metadata),
        collections=self.collections,  # carry through unchanged
    )
```

**Step 4: Run, verify pass**

```
uv run pytest tests/test_config.py -v
```

**Step 5: Commit**

```bash
git add src/lif_figure/config.py tests/test_config.py
git commit -m "feat: add Config.resolve_for for per-collection merge"
```

---

## Task 5: Add `collection_key` helper

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

In `tests/test_cli.py`, add (importing `collection_key`):

```python
from lif_figure.cli import collection_key


class TestCollectionKey:
    """collection_key returns the dirname of a series name."""

    def test_bare_series(self):
        assert collection_key("Series001") == ""

    def test_single_collection(self):
        assert collection_key("1/Series001") == "1"

    def test_nested(self):
        assert collection_key("A/B/Series001") == "A/B"

    def test_trailing_slash(self):
        # Defensive: should treat 'A/' as collection 'A' with empty leaf,
        # but per the design dirname semantics, returns 'A'.
        assert collection_key("A/") == "A"
```

**Step 2: Run, verify fail**

**Step 3: Implement**

In `src/lif_figure/cli.py`:

```python
def collection_key(series_name: str) -> str:
    """Return the collection portion of a series name (everything before the
    last '/'). Bare series with no '/' return ''."""
    if "/" not in series_name:
        return ""
    return series_name.rsplit("/", 1)[0]
```

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: add collection_key helper"
```

---

## Task 6: Default `--output` to `<lif-dir>/figures/`

**Why:** New default per design. Anchor outputs next to the LIF.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

We need an integration-flavored CLI test that doesn't actually require a LIF parsable by readlif. Use a tiny fixture or mock the `list_series`/`read_series` calls. Given existing tests already use `CliRunner` and a non-existent path triggers early exit, the cleanest test is to assert the *resolved default* by inspecting click's parsed default — but Click materializes `--output` lazily. Easier: assert via end-to-end run against a real fixture.

Check `tests/fixtures/` and `tests/conftest.py` for an existing tiny LIF fixture. If one exists, use it; otherwise this test goes alongside Task 7 where the same fixture is reused. **For this task**, use a unit-style test of a new helper:

```python
from lif_figure.cli import default_output_dir, default_config_path


class TestDefaultPaths:
    def test_default_output_is_sibling_figures(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        assert default_output_dir(lif) == lif.parent / "figures"

    def test_default_config_is_sibling_yaml(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        assert default_config_path(lif) == lif.parent / "lif-figure.yaml"
```

**Step 2: Run, verify fail**

**Step 3: Implement**

In `cli.py`:

```python
def default_output_dir(lif_path: Path) -> Path:
    return lif_path.resolve().parent / "figures"


def default_config_path(lif_path: Path) -> Path:
    return lif_path.resolve().parent / "lif-figure.yaml"
```

**Don't wire them into the CLI yet** — Task 8 does that after the subcommand restructure.

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: add default_output_dir and default_config_path helpers"
```

---

## Task 7: Restructure CLI as a `click.Group` with `DefaultGroup` shim

**Why:** We need `lif-figure init ...` to coexist with the existing `lif-figure FILE ...` invocation. A `DefaultGroup` subclass routes unmatched first args to a default subcommand.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: existing `tests/test_cli.py` (must keep passing)

**Step 1: Write the failing test (or in this case, a new one for `init` plumbing)**

We're not implementing `init`'s logic yet, just registering a stub command. New test:

```python
def test_cli_has_init_subcommand():
    runner = CliRunner()
    result = runner.invoke(main, ["init", "--help"])
    assert result.exit_code == 0
    assert "init" in result.output.lower()


def test_cli_default_invocation_still_works():
    """`lif-figure FILE --channels X` (no subcommand) still routes to
    figure generation, raising the standard 'file not found' error."""
    runner = CliRunner()
    result = runner.invoke(main, ["nonexistent.lif", "--channels", "DAPI"])
    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "exist" in result.output.lower()
```

The second test should already pass via the DefaultGroup shim.

**Step 2: Run, verify fail**

```
uv run pytest tests/test_cli.py::test_cli_has_init_subcommand -v
```

Expected: FAIL — no `init` subcommand.

**Step 3: Implement**

Restructure `cli.py`:

```python
class DefaultGroup(click.Group):
    """Group that routes unrecognized first args to a default subcommand.

    ``lif-figure foo.lif --channels X`` falls through to the ``figures``
    command; ``lif-figure init foo.lif`` routes normally."""

    default_command: str = "figures"

    def resolve_command(self, ctx, args):
        try:
            return super().resolve_command(ctx, args)
        except click.UsageError:
            args.insert(0, self.default_command)
            return super().resolve_command(ctx, args)


@click.group(cls=DefaultGroup)
def main() -> None:
    """Generate publication-ready figure panels from LIF files."""


# Rename the existing main implementation to `figures`:
@main.command(name="figures")
@click.argument(...)
# ... all existing options ...
def figures(...):
    """(existing body unchanged)"""


@main.command(name="init")
@click.argument("input_file", type=click.Path(exists=True))
@click.option("-o", "--output", type=click.Path(), default=None,
              help="Output YAML path (default: <lif-dir>/lif-figure.yaml)")
@click.option("--force", is_flag=True, default=False,
              help="Overwrite if the output file already exists")
def init_cmd(input_file: str, output: Optional[str], force: bool) -> None:
    """Scaffold a lif-figure.yaml from a LIF file."""
    raise NotImplementedError("init implemented in Task 12")
```

**Note:** the `figures` command body is the existing `main` body, copied verbatim and renamed. Do not modify behavior in this task.

**Step 4: Run, verify pass**

```
uv run pytest tests/test_cli.py -v
```

All existing tests should still pass; the two new ones should pass too.

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "refactor: restructure CLI as click.Group with DefaultGroup"
```

---

## Task 8: Wire CLI defaults to LIF-anchored paths

**Why:** Use the helpers from Task 6 inside the `figures` command.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

Need a real LIF fixture for end-to-end. Inspect `tests/fixtures/` and `tests/test_real_lif.py` (untracked) to find or pick the smallest fixture. If a tiny fixture exists, write:

```python
def test_default_output_dir_is_lif_sibling(tmp_path, tiny_lif_fixture):
    """When --output is omitted, figures land in <lif-dir>/figures/."""
    # Copy the fixture into tmp_path so we don't pollute the repo.
    lif_path = tmp_path / "exp.lif"
    lif_path.write_bytes(tiny_lif_fixture.read_bytes())

    runner = CliRunner()
    # Use cwd=tmp_path's PARENT so cwd != lif_path's dir.
    with runner.isolated_filesystem() as fs:
        result = runner.invoke(
            main,
            [str(lif_path), "--channels", "DAPI,GFP,mCherry"],
        )

    assert result.exit_code == 0, result.output
    assert (lif_path.parent / "figures").is_dir()
    assert not (Path(fs) / "figures").exists()
```

If no tiny fixture exists, **skip the integration test** and instead unit-test the resolution logic by extracting a helper:

```python
def resolve_output(explicit: Optional[str], lif_path: Path) -> Path:
    return Path(explicit).expanduser() if explicit else default_output_dir(lif_path)
```

and test:

```python
def test_resolve_output_explicit_wins(tmp_path):
    lif = tmp_path / "exp.lif"; lif.touch()
    assert resolve_output("./figs", lif) == Path("./figs")


def test_resolve_output_default_is_lif_sibling(tmp_path):
    lif = tmp_path / "exp.lif"; lif.touch()
    assert resolve_output(None, lif) == lif.resolve().parent / "figures"
```

Choose the unit-test path unless a fixture is already present and the integration test is fast (<1s).

**Step 2: Run, verify fail**

**Step 3: Implement**

Change the `--output` option default from `"./figures"` to `None`. After `input_path` is validated, compute:

```python
output_path = (
    Path(output).expanduser() if output else default_output_dir(input_path)
)
```

Apply the same pattern to config auto-detection:

```python
config_path = Path(config).expanduser() if config else None
if config_path is None:
    sibling = default_config_path(input_path)
    cwd_default = Path("lif-figure.yaml")
    if sibling.exists():
        config_path = sibling
    elif cwd_default.exists():
        config_path = cwd_default
cfg = load_config(config_path)
```

Remove the existing post-`load_config` cwd auto-detect block; it is now folded into the lookup chain above.

**Update the help text** for `--output` to: `"Output directory (default: <lif-dir>/figures)"`.

**Step 4: Run, verify pass**

```
uv run pytest tests/test_cli.py -v
```

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: anchor default output and config paths to LIF directory"
```

---

## Task 9: Channels become optional on the CLI

**Why:** Now that channels can come from YAML or per-collection, `--channels` must not be `required=True`. We'll error per-series later if it remains unresolved.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

```python
def test_cli_channels_optional_when_provided_via_config(tmp_path):
    """If channels is in YAML, the CLI doesn't require --channels."""
    cfg = tmp_path / "lif-figure.yaml"
    cfg.write_text('channels: "DAPI,GFP"\n')

    runner = CliRunner()
    result = runner.invoke(
        main,
        ["nonexistent.lif", "--config", str(cfg)],
    )

    # Should fail at "file not found", NOT at "missing --channels".
    assert "Missing option" not in result.output
    assert "not found" in result.output.lower() or "exist" in result.output.lower()


def test_cli_existing_test_still_passes_when_channels_required():
    # The original test_cli_requires_channels expected an error when no
    # channels source exists at all. After Task 10 (resolve at runtime),
    # a missing-channels error appears once we read the LIF series. For
    # `nonexistent.lif`, file-not-found wins first. So update that test
    # to assert file-not-found, not 'channels'.
    pass  # placeholder; the original test will be updated below.
```

Update the existing `test_cli_requires_channels` to reflect the new behavior — it now passes `nonexistent.lif`, which returns file-not-found. Rename the test to `test_cli_errors_on_missing_lif` (or merge with `test_cli_requires_lif_file`). If they become duplicates, delete one.

**Step 2: Run, verify fail**

```
uv run pytest tests/test_cli.py -v
```

Expected: original `test_cli_requires_channels` fails to assert "channels" because `--channels` is no longer required. New test fails because `--channels` is still `required=True`.

**Step 3: Implement**

In `figures` command:

```python
@click.option("--channels", "-c", default=None, ...)  # remove required=True
```

Then update the `test_cli_requires_channels` test to delete it (it's redundant with `test_cli_requires_lif_file` once channels is optional).

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: make --channels optional (resolved per-series)"
```

---

## Task 10: Per-series resolution in the figures loop

**Why:** Replace the global `channel_names` and `cfg` usages inside the per-series loop with `cfg.resolve_for(collection_key(series_name))`.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py` and possibly `tests/test_integration.py`

**Step 1: Write the failing test**

A unit test using a fake LIF reader is heavier than warranted. Use a small integration-style test if a fixture exists; otherwise do a focused unit test on a refactored helper.

Refactor first: extract the resolution logic into a helper used by the loop:

```python
def resolve_series_config(
    base: Config,
    series_name: str,
    cli_overrides: dict,
) -> Config:
    """Return the effective Config for one series.

    cli_overrides come from CLI flags (already-applied to base). This
    function applies the per-collection block on top."""
    return base.resolve_for(collection_key(series_name))
```

(`cli_overrides` is plumbed in for symmetry with Task 11's conflict detection — for now it's unused but kept so the signature is stable.)

Test:

```python
def test_resolve_series_config_uses_collection_block():
    base = Config(
        channels=["DAPI", "Ch1"],
        collections={"1": {"channels": "DAPI,ALFA"}},
    )
    assert resolve_series_config(base, "1/Series001", {}).channels == ["DAPI", "ALFA"]


def test_resolve_series_config_falls_through_to_base():
    base = Config(channels=["A", "B"], collections={"1": {"background": "white"}})
    assert resolve_series_config(base, "Series001", {}).channels == ["A", "B"]
```

**Step 2: Run, verify fail**

**Step 3: Implement**

Add `resolve_series_config` to `cli.py`. In the `figures` command body:

1. Before entering the per-series loop, populate `cfg` from CLI flags:
   - `cfg.channels = cli_channels_list` (only if `--channels` was given)
   - `cfg.background = background` (only if `--background` was given)
   - `cfg.zstack = zstack`
   - `cfg.per_slice_norm = per_slice_norm`
   - `cfg.show_metadata = not no_metadata`
   - `cfg.auto_contrast_percentiles = ...` (existing block, unchanged)

2. Inside the loop:
   ```python
   series_cfg = resolve_series_config(cfg, series_name, {})
   if series_cfg.channels is None:
       click.echo(
           f" [SKIP: no channels configured for collection "
           f"'{collection_key(series_name)}']"
       )
       continue
   channel_names = series_cfg.channels
   # use series_cfg in place of cfg from here
   ```

3. Replace every other use of `cfg` (background, auto_contrast_percentiles, etc.) inside the loop with `series_cfg`.

**Step 4: Run, verify pass**

```
uv run pytest -v
```

The full suite should still pass. Existing tests that don't exercise per-collection see `series_cfg == cfg.resolve_for("")` which equals base config when there's no `""` key.

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: resolve per-series Config inside figures loop"
```

---

## Task 11: CLI/YAML conflict detection at startup

**Why:** Per design, if a field is set both via CLI and any per-collection block, error.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing tests**

```python
def test_cli_conflict_on_channels(tmp_path):
    """--channels on CLI + channels in any collection block → error."""
    cfg = tmp_path / "lif-figure.yaml"
    cfg.write_text(
        'collections:\n'
        '  "1":\n'
        '    channels: "DAPI,ALFA,FLAG"\n'
    )
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["nonexistent.lif", "--channels", "DAPI,GFP", "--config", str(cfg)],
    )
    assert result.exit_code != 0
    assert "channels" in result.output.lower()
    assert "1" in result.output  # offending collection key listed


def test_cli_conflict_on_background(tmp_path):
    cfg = tmp_path / "lif-figure.yaml"
    cfg.write_text(
        'collections:\n'
        '  "exp":\n'
        '    background: "white"\n'
    )
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["nonexistent.lif", "--background", "black", "--config", str(cfg),
         "--channels", "DAPI"],
    )
    assert result.exit_code != 0
    assert "background" in result.output.lower()


def test_cli_no_conflict_when_only_collection_sets_field(tmp_path):
    """Per-collection field WITHOUT a CLI counterpart should not error."""
    cfg = tmp_path / "lif-figure.yaml"
    cfg.write_text(
        'collections:\n'
        '  "1":\n'
        '    channels: "DAPI,ALFA"\n'
    )
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["nonexistent.lif", "--config", str(cfg)],
    )
    # Should fail at file-not-found, not at conflict.
    assert "conflict" not in result.output.lower()
```

**Step 2: Run, verify fail**

**Step 3: Implement**

Add to `cli.py`:

```python
# Mapping: CLI flag dest name -> field name in collection block.
_CONFLICT_FIELDS = {
    "channels": "channels",
    "background": "background",
    "zstack": "zstack",
    "per_slice_norm": "per_slice_norm",
    "auto_contrast": "auto_contrast_percentiles",
    "no_metadata": "show_metadata",
}


def detect_conflicts(cli_set: set[str], collections: dict[str, dict]) -> list[str]:
    """Return human-readable error lines, one per conflicting field."""
    errors = []
    for cli_name, block_field in _CONFLICT_FIELDS.items():
        if cli_name not in cli_set:
            continue
        offenders = sorted(
            key for key, block in collections.items()
            if isinstance(block, dict) and block_field in block
        )
        if offenders:
            errors.append(
                f"Field '{block_field}' is set both via --{cli_name.replace('_', '-')} "
                f"and in collections: {', '.join(repr(k) for k in offenders)}. "
                f"Remove one source."
            )
    return errors
```

In the `figures` command, after CLI parsing and `load_config`:

```python
cli_set = {
    name for name in _CONFLICT_FIELDS
    if locals().get(name) not in (None, False)  # only flags actually given
}
errors = detect_conflicts(cli_set, cfg.collections)
if errors:
    for line in errors:
        click.echo(f"Error: {line}", err=True)
    sys.exit(1)
```

**Caveat:** `--no-metadata` is a `bool` flag whose default is `False`, so we cannot tell "user gave it" from "default". Click solves this with `click.Context.get_parameter_source`. Use that:

```python
ctx = click.get_current_context()

def was_provided(name: str) -> bool:
    src = ctx.get_parameter_source(name)
    return src is not None and src.name != "DEFAULT"

cli_set = {name for name in _CONFLICT_FIELDS if was_provided(name)}
```

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: error on CLI/YAML field conflicts"
```

---

## Task 12: Unused-collection-key warning

**Why:** Per design: a `collections:` key not used by any series should warn (not error), since one config may be shared across multiple LIFs.

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

This needs a real LIF fixture or a mock. Easier: extract a helper.

```python
from lif_figure.cli import unused_collection_keys


def test_unused_collection_keys_returns_empty_when_all_used():
    series = ["1/A", "1/B", "2/C"]
    cfg = Config(collections={"1": {}, "2": {}})
    assert unused_collection_keys(series, cfg) == []


def test_unused_collection_keys_lists_orphans():
    series = ["1/A"]
    cfg = Config(collections={"1": {}, "2": {}, "3": {}})
    assert unused_collection_keys(series, cfg) == ["2", "3"]
```

**Step 2: Run, verify fail**

**Step 3: Implement**

```python
def unused_collection_keys(series_names: list[str], cfg: Config) -> list[str]:
    used = {collection_key(s) for s in series_names}
    return sorted(k for k in cfg.collections if k not in used)
```

In `figures`, after `series_names` is finalized:

```python
unused = unused_collection_keys(series_names, cfg)
if unused:
    click.echo(
        f"Warning: collection keys with no matching series: "
        f"{', '.join(repr(k) for k in unused)}",
        err=True,
    )
```

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_cli.py
git commit -m "feat: warn when collection keys match no series"
```

---

## Task 13: `init` scaffolder (pure function)

**Why:** Generate the YAML text from a list of series. Pure function, testable without CLI.

**Files:**
- Create: `src/lif_figure/init.py`
- Test: `tests/test_init.py` (new)

**Step 1: Write the failing tests**

Create `tests/test_init.py`:

```python
"""Tests for the init scaffolder."""

from datetime import date

from lif_figure.init import scaffold_yaml


def test_scaffold_one_collection():
    yaml_text = scaffold_yaml(
        lif_name="exp.lif",
        today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/Series001", 3),
            ("1/Series002", 3),
        ],
    )
    assert "exp.lif" in yaml_text
    assert "2026-05-08" in yaml_text
    assert '"1":' in yaml_text
    assert "DAPI,Ch1,Ch2" in yaml_text
    # Series listing comment
    assert "1/Series001" in yaml_text
    assert "1/Series002" in yaml_text


def test_scaffold_multiple_collections_first_seen_order():
    yaml_text = scaffold_yaml(
        lif_name="x.lif",
        today=date(2026, 5, 8),
        series_to_channel_count=[
            ("2/A", 2),
            ("1/A", 2),
            ("2/B", 2),
        ],
    )
    # '2' should come before '1' since '2/A' was seen first.
    assert yaml_text.index('"2":') < yaml_text.index('"1":')


def test_scaffold_bare_series_uses_empty_key():
    yaml_text = scaffold_yaml(
        lif_name="x.lif",
        today=date(2026, 5, 8),
        series_to_channel_count=[("Series001", 2)],
    )
    assert '"":' in yaml_text


def test_scaffold_truncates_long_series_lists():
    pairs = [(f"1/S{i:03d}", 3) for i in range(10)]
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=pairs,
    )
    assert "...7 more" in yaml_text  # 10 - 3 shown


def test_scaffold_warns_on_inconsistent_channel_counts():
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/A", 3), ("1/B", 3), ("1/C", 2),
        ],
    )
    # Modal count is 3.
    assert "DAPI,Ch1,Ch2" in yaml_text
    assert "WARNING" in yaml_text


def test_scaffold_channel_placeholder_arity():
    yaml_text = scaffold_yaml(
        lif_name="x.lif", today=date(2026, 5, 8),
        series_to_channel_count=[("1/A", 4)],
    )
    assert "DAPI,Ch1,Ch2,Ch3" in yaml_text


def test_scaffold_empty_input_raises():
    import pytest
    with pytest.raises(ValueError, match="No series"):
        scaffold_yaml(
            lif_name="x.lif", today=date(2026, 5, 8),
            series_to_channel_count=[],
        )
```

**Step 2: Run, verify fail**

```
uv run pytest tests/test_init.py -v
```

**Step 3: Implement**

`src/lif_figure/init.py`:

```python
"""Scaffold a lif-figure.yaml from a LIF file's series listing."""

from collections import Counter, OrderedDict
from datetime import date


def _placeholder_channels(n: int) -> str:
    if n <= 0:
        return ""
    if n == 1:
        return "DAPI"
    return ",".join(["DAPI"] + [f"Ch{i}" for i in range(1, n)])


def _collection_key(series_name: str) -> str:
    if "/" not in series_name:
        return ""
    return series_name.rsplit("/", 1)[0]


def scaffold_yaml(
    *,
    lif_name: str,
    today: date,
    series_to_channel_count: list[tuple[str, int]],
) -> str:
    """Return YAML text scaffolding a lif-figure.yaml for the given LIF.

    series_to_channel_count is a list of (series_name, n_channels) in the
    order they appear in the LIF.
    """
    if not series_to_channel_count:
        raise ValueError("No series in input; cannot scaffold config.")

    grouped: "OrderedDict[str, list[tuple[str, int]]]" = OrderedDict()
    for name, n in series_to_channel_count:
        key = _collection_key(name)
        grouped.setdefault(key, []).append((name, n))

    lines: list[str] = []
    lines.append(f"# generated by `lif-figure init {lif_name}` on {today.isoformat()}")
    lines.append("# global defaults — uncomment to set")
    lines.append("# colors:")
    lines.append("#   ALFA: magenta")
    lines.append("# auto_contrast_percentiles: [0.1, 99.9]")
    lines.append("")
    lines.append("collections:")

    for key, members in grouped.items():
        names = [n for n, _ in members]
        counts = [c for _, c in members]
        modal_count, _ = Counter(counts).most_common(1)[0]
        placeholder = _placeholder_channels(modal_count)

        head = ", ".join(names[:3])
        tail = f", ...{len(names) - 3} more" if len(names) > 3 else ""
        comment = f"# {len(names)} series: {head}{tail}"

        lines.append(f'  "{key}":  {comment}')

        warn = ""
        if len(set(counts)) > 1:
            warn = f"  # WARNING: series have channel counts {sorted(set(counts))}"
        lines.append(f'    channels: "{placeholder}"  # TODO: rename{warn}')

    return "\n".join(lines) + "\n"
```

**Step 4: Run, verify pass**

**Step 5: Commit**

```bash
git add src/lif_figure/init.py tests/test_init.py
git commit -m "feat: add scaffold_yaml for lif-figure init"
```

---

## Task 14: Wire `init` subcommand to scaffolder

**Files:**
- Modify: `src/lif_figure/cli.py`
- Test: `tests/test_init.py`

**Step 1: Write the failing tests**

Append to `tests/test_init.py`:

```python
from pathlib import Path

import pytest
from click.testing import CliRunner

from lif_figure.cli import main


# Use a tiny LIF fixture if present; otherwise mock list_series in cli.
# Approach: monkeypatch lif_figure.cli.list_series and read_series-like
# accessors used by init.

def test_init_writes_default_path_next_to_lif(tmp_path, monkeypatch):
    lif = tmp_path / "data" / "exp.lif"
    lif.parent.mkdir()
    lif.touch()

    from lif_figure import cli
    monkeypatch.setattr(cli, "list_series", lambda p: ["1/Series001", "1/Series002"])
    monkeypatch.setattr(
        cli, "read_channel_counts",
        lambda p, names: [3 for _ in names],
    )

    runner = CliRunner()
    result = runner.invoke(main, ["init", str(lif)])

    assert result.exit_code == 0, result.output
    out = lif.parent / "lif-figure.yaml"
    assert out.exists()
    text = out.read_text()
    assert '"1":' in text


def test_init_refuses_overwrite_without_force(tmp_path, monkeypatch):
    lif = tmp_path / "exp.lif"
    lif.touch()
    existing = tmp_path / "lif-figure.yaml"
    existing.write_text("preserved\n")

    from lif_figure import cli
    monkeypatch.setattr(cli, "list_series", lambda p: ["S1"])
    monkeypatch.setattr(cli, "read_channel_counts", lambda p, names: [2])

    runner = CliRunner()
    result = runner.invoke(main, ["init", str(lif)])
    assert result.exit_code != 0
    assert "exists" in result.output.lower()
    assert existing.read_text() == "preserved\n"


def test_init_force_overwrites(tmp_path, monkeypatch):
    lif = tmp_path / "exp.lif"
    lif.touch()
    existing = tmp_path / "lif-figure.yaml"
    existing.write_text("preserved\n")

    from lif_figure import cli
    monkeypatch.setattr(cli, "list_series", lambda p: ["S1"])
    monkeypatch.setattr(cli, "read_channel_counts", lambda p, names: [2])

    runner = CliRunner()
    result = runner.invoke(main, ["init", str(lif), "--force"])
    assert result.exit_code == 0
    assert existing.read_text() != "preserved\n"


def test_init_explicit_output_path(tmp_path, monkeypatch):
    lif = tmp_path / "exp.lif"
    lif.touch()
    target = tmp_path / "elsewhere" / "config.yaml"
    target.parent.mkdir()

    from lif_figure import cli
    monkeypatch.setattr(cli, "list_series", lambda p: ["S1"])
    monkeypatch.setattr(cli, "read_channel_counts", lambda p, names: [2])

    runner = CliRunner()
    result = runner.invoke(main, ["init", str(lif), "-o", str(target)])
    assert result.exit_code == 0
    assert target.exists()
```

**Step 2: Run, verify fail**

**Step 3: Implement**

In `src/lif_figure/cli.py`:

```python
from datetime import date as _date_today
from lif_figure.init import scaffold_yaml


def read_channel_counts(lif_path: Path, series_names: list[str]) -> list[int]:
    """Return channel count per series. Lightweight: reads metadata only."""
    lif = LifFile(str(lif_path))
    images = list(lif.get_iter_image())
    name_to_count = {img.name: img.channels for img in images}
    return [name_to_count[name] for name in series_names]
```

(Adjust the attribute names to match `readlif`'s actual API; check `reader.py` to see how channels are determined for a series.)

Replace the `init_cmd` stub from Task 7:

```python
@main.command(name="init")
@click.argument("input_file", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--output", type=click.Path(), default=None,
              help="Output YAML path (default: <lif-dir>/lif-figure.yaml)")
@click.option("--force", is_flag=True, default=False,
              help="Overwrite if the output file already exists")
def init_cmd(input_file: str, output: Optional[str], force: bool) -> None:
    """Scaffold a lif-figure.yaml from a LIF file."""
    lif_path = Path(input_file).expanduser().resolve()

    output_path = Path(output).expanduser() if output else default_config_path(lif_path)
    if output_path.exists() and not force:
        click.echo(f"Error: {output_path} exists; use --force to overwrite.", err=True)
        sys.exit(1)

    series_names = list_series(lif_path)
    if not series_names:
        click.echo(f"Error: No series found in {lif_path}.", err=True)
        sys.exit(1)
    counts = read_channel_counts(lif_path, series_names)
    yaml_text = scaffold_yaml(
        lif_name=lif_path.name,
        today=_date_today.today(),
        series_to_channel_count=list(zip(series_names, counts)),
    )
    output_path.write_text(yaml_text)
    click.echo(f"Wrote {output_path}")
```

**Step 4: Run, verify pass**

```
uv run pytest -v
```

**Step 5: Commit**

```bash
git add src/lif_figure/cli.py tests/test_init.py
git commit -m "feat: wire init subcommand to scaffolder"
```

---

## Task 15: README + CHANGELOG updates

**Files:**
- Modify: `README.md`
- Modify: `CHANGELOG.md` (create if missing)

**Step 1:** Update `README.md`:
- Document `lif-figure init` under usage.
- Document the per-collection YAML format with the 4-collection example from the design.
- Document the new default output path (`<lif-dir>/figures/`) and config auto-detection order.
- Note in the Migration / Breaking Changes section that the cwd-relative `./figures/` default is gone.

**Step 2:** Add a CHANGELOG entry:

```markdown
## Unreleased

### Added
- `lif-figure init INPUT.lif` scaffolds `lif-figure.yaml` from a LIF.
- `collections:` block in the YAML allows per-collection overrides of any
  config field (matched by exact collection path).

### Changed
- Default `--output` is now `<lif-dir>/figures/` (was `./figures/`).
- Config auto-detection prefers `<lif-dir>/lif-figure.yaml` over the cwd
  copy.
- `--channels` is no longer required on the CLI when set in the YAML.

### Errors / warnings
- Setting the same field via CLI and per-collection YAML now errors.
- Collection keys with no matching series emit a warning.
```

**Step 3: Commit**

```bash
git add README.md CHANGELOG.md
git commit -m "docs: document per-collection config and init command"
```

---

## Final verification

```
uv run pytest -v
uv run ruff check src tests
```

Both should pass cleanly. If `ruff` is not configured for this repo, skip it.

## Out of scope (do not implement)

- Glob/regex collection matching.
- Ancestor walk for nested collections.
- Compare-mode interaction with per-collection labels.
- Restoring the old cwd-relative `./figures/` default.
- Windows reserved component names.
