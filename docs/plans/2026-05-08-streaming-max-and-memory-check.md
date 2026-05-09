# Streaming max + memory prediction

**Goal:** Avoid OOMing on large LIF series. Two changes: (1) max projection
streams Z slices instead of materializing the full stack, dropping peak RAM
from `Z × C × H × W` to `2 × C × H × W`; (2) before reading any series, predict
its in-RAM size and skip with a clear message if it exceeds a configurable
fraction of available RAM (default 0.75).

**Architecture:**

- `reader.read_series` branches on mode early. `max` mode uses streaming
  (`np.maximum(out=acc)` over Z); `frames` and `rows` keep today's
  load-the-whole-stack path because they render every slice.
- New helper `reader.predict_series_bytes(info, mode)` returns expected bytes
  given the LIF info dict and the zstack mode, accounting for streaming.
- `Config` gains `max_memory_fraction: float = 0.75`. CLI flag
  `--max-memory-fraction` overrides.
- The per-series loop in `cli.figures()` predicts before calling
  `read_series`. If predicted > available × fraction, skip with
  `[SKIP: predicted N.N GB exceeds NN% of available RAM (M.M GB)]`.
- `psutil` becomes a runtime dependency.

---

## Task 1: Streaming max projection in `read_series`

**Files:** `src/lif_figure/reader.py`, `tests/test_reader.py`

**Test first** — pin behavioral parity with the current loaded-then-projected
path for `max` mode, using a synthetic in-memory image:

```python
def test_max_mode_streams_to_same_result(monkeypatch):
    """max mode produces the same array whether loaded fully or streamed."""
    # Build a fake LifFile with deterministic per-slice values so we can
    # compute the expected max projection.
    ...
```

A simpler test just asserts the returned shape and values match
`np.max(stack, axis=0)` for a known stack. Use a temp LIF fixture if one
exists; otherwise mock `LifFile` and `image.get_frame`.

**Implementation:**

```python
def _streaming_max(image, n_z, n_c, z_range=None) -> np.ndarray:
    z_indices = range(z_range[0], z_range[1] + 1) if z_range else range(n_z)
    acc = None
    for z in z_indices:
        slice_data = np.stack(
            [np.array(image.get_frame(z=z, t=0, c=c)) for c in range(n_c)],
            axis=0,
        )
        if acc is None:
            acc = slice_data.copy()
        else:
            np.maximum(acc, slice_data, out=acc)
    return acc
```

In `read_series`, branch:

```python
mode, z_range = parse_zstack_mode(zstack_mode)
if mode == "max":
    data = _streaming_max(image, n_z, n_channels, z_range)
    return data, pixel_size_um, z_pixel_size_um
# else: existing frames/rows path unchanged
```

Existing `apply_max_projection` becomes unused for `read_series` but stays
public for any external callers; mark with a one-line note that
`read_series` now streams.

**Commit:** `perf: stream max projection over Z slices`

---

## Task 2: `predict_series_bytes` helper

**Files:** `src/lif_figure/reader.py`, `tests/test_reader.py`

**Test first:**

```python
def test_predict_bytes_max_mode_uses_two_slices():
    info = {"channels": 4, "dims": _dims(z=50, x=2048, y=2048),
            "bit_depth": [16]}
    # max mode after streaming: 2 × C × H × W × 2 bytes
    assert predict_series_bytes(info, "max") == 2 * 4 * 2048 * 2048 * 2

def test_predict_bytes_rows_mode_uses_full_stack():
    info = {"channels": 4, "dims": _dims(z=50, x=2048, y=2048),
            "bit_depth": [16]}
    assert predict_series_bytes(info, "rows") == 50 * 4 * 2048 * 2048 * 2

def test_predict_bytes_defaults_to_16_bit_when_missing():
    info = {"channels": 2, "dims": _dims(z=10, x=512, y=512)}
    assert predict_series_bytes(info, "rows") == 10 * 2 * 512 * 512 * 2

def test_predict_bytes_treats_missing_z_as_one():
    info = {"channels": 1, "dims": _dims(z=None, x=512, y=512),
            "bit_depth": [16]}
    assert predict_series_bytes(info, "max") == 2 * 1 * 512 * 512 * 2
```

(`_dims` is a tiny test helper that builds an object with `.x`, `.y`, `.z`
attributes — `types.SimpleNamespace` works.)

**Implementation:**

```python
def predict_series_bytes(info: dict, mode: str) -> int:
    """Predict in-RAM bytes for read_series(... mode=...).

    `max` mode streams, so peak RAM is 2 slices. `frames` and `rows` keep
    the full stack in memory. Defaults to 16-bit when bit_depth is absent.
    """
    dims = info["dims"]
    n_z = getattr(dims, "z", None) or 1
    n_c = info.get("channels", 1)
    h = getattr(dims, "y", 1) or 1
    w = getattr(dims, "x", 1) or 1
    bits = (info.get("bit_depth") or [16])[0]
    bytes_per_px = max(bits // 8, 1)
    slice_bytes = n_c * h * w * bytes_per_px
    return (2 if mode == "max" else n_z) * slice_bytes
```

**Commit:** `feat: predict in-RAM bytes per series for memory checks`

---

## Task 3: Memory threshold check + CLI/config wiring

**Files:** `src/lif_figure/config.py`, `src/lif_figure/cli.py`,
`tests/test_config.py`, `tests/test_cli.py`, `pyproject.toml`.

### 3a: psutil dependency + `Config.max_memory_fraction`

Add `psutil` to `pyproject.toml` `dependencies`. Run `uv sync`.

In `Config` (config.py):

```python
max_memory_fraction: float = 0.75
```

Plumb through `load_config` (read `max_memory_fraction` from YAML, default
0.75).

Tests:
- `Config().max_memory_fraction == 0.75`
- YAML override loads correctly
- Per-collection / per-series block can NOT override this (it's a global; not
  in `_CONFLICT_FIELDS`)

### 3b: CLI flag `--max-memory-fraction`

In `figures()` add the option:

```python
@click.option(
    "--max-memory-fraction",
    type=float,
    default=None,
    help="Skip a series if predicted in-RAM size exceeds this fraction "
         "of available system RAM (default: 0.75).",
)
```

If provided, override `cfg.max_memory_fraction`.

### 3c: Pre-read prediction + skip

In the per-series loop (cli.py), BEFORE `read_series`:

```python
import psutil
info = lif.image_list[series_idx]   # already have lif open
predicted = predict_series_bytes(info, zstack)
available = psutil.virtual_memory().available
budget = int(available * cfg.max_memory_fraction)
if predicted > budget:
    pct = int(cfg.max_memory_fraction * 100)
    click.echo(
        f" [SKIP: predicted {predicted / 1e9:.1f} GB exceeds "
        f"{pct}% of available RAM ({available / 1e9:.1f} GB)]"
    )
    continue
```

The current loop doesn't have direct access to `series_idx` (it iterates by
name). Either look up the index by name (mirror `read_series`'s lookup) or
expose an `info_for(name)` helper in `reader.py`. Pick whichever is shorter.

Tests (integration via CliRunner):

```python
def test_skip_when_predicted_exceeds_budget(tmp_path, monkeypatch):
    """A series whose predicted size > fraction × available RAM is skipped."""
    # Stub psutil.virtual_memory to return a small available value, and stub
    # predict_series_bytes (or use a tiny fraction so the real prediction
    # exceeds it). Assert the SKIP line appears in output.
    ...

def test_max_memory_fraction_flag_overrides_default(...):
    ...
```

**Commits:**
- `feat: add max_memory_fraction config field`
- `feat: --max-memory-fraction CLI flag`
- `feat: skip series whose predicted size exceeds memory budget`

(Or one combined commit `feat: skip series exceeding memory budget` if the
TDD seam doesn't naturally split.)

---

## Out of scope

- Streaming `frames` and `rows` modes. Each genuinely needs every slice.
- Disk-backed arrays (memmap, zarr). If a single slice doesn't fit in RAM,
  that's a much bigger redesign.
- Tile-based reading (chunked H × W). Same reason.
- Predicting metadata-extraction memory (negligible).

## Test plan summary

- `test_reader.py`: streaming max parity, `predict_series_bytes` for each
  mode, missing-bit-depth default, missing-z default.
- `test_config.py`: default fraction, YAML loads.
- `test_cli.py`: skip on prediction-over-budget, `--max-memory-fraction`
  override.

Final: full suite green; ruff clean; ty clean (the pre-existing matplotlib
stub diagnostics in `figure.py` are not introduced by this change).
