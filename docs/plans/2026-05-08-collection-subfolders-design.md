# Collection-aware output paths

## Problem

LIF series names can include collection paths separated by `/`, e.g.
`Experiment A/Subgroup/Series001`. Today `sanitize_filename` replaces every
`/` with `_`, so all output files land flat in the output directory:

```
output/Experiment A_Subgroup_Series001.pdf
```

This loses the LIF's hierarchy and makes large multi-collection acquisitions
unnavigable.

## Goal

Mirror the LIF collection hierarchy as subdirectories of the output directory:

```
output/Experiment A/Subgroup/Series001.pdf
```

Series with no collection prefix continue to write directly to the output
root.

## Implementation

Add a helper that converts a series name into a relative `Path`, sanitizing
each path component but preserving `/` as the directory separator.

```python
def series_to_path(series_name: str) -> Path:
    """Convert a series name (possibly with '/' collection separators) to a
    relative Path with each component sanitized for the filesystem."""
    parts = [
        re.sub(r'[\\:*?"<>|]', "_", p)
        for p in series_name.split("/")
        if p and p not in {".", ".."}
    ]
    return Path(*parts) if parts else Path("_")
```

Notes:
- `/` is dropped from the replacement set since it is now meaningful.
- Empty components (leading/trailing/double slashes) are filtered out.
- `.` and `..` components are filtered to prevent escaping the output dir.

`sanitize_filename` stays for non-series strings if any exist; otherwise it
can be removed.

### CLI call sites

The three call sites in `src/lif_figure/cli.py` change as follows.

Single-figure modes (lines 320-321 and 366-367):

```python
rel = series_to_path(series_name)
output_file = output_path / rel.with_suffix(".pdf")
output_file.parent.mkdir(parents=True, exist_ok=True)
save_figure(fig, output_file, cfg.background)
```

Frames mode (line 329):

```python
subdir = output_path / series_to_path(series_name)
subdir.mkdir(parents=True, exist_ok=True)
# existing per-frame loop writes z00.pdf, z01.pdf, ... into subdir
```

The top-level `output_path.mkdir(parents=True, exist_ok=True)` at line 282
stays. Per-series `parent.mkdir` handles the new collection directories.

## Tests

Unit tests for `series_to_path`:

- `"Series001"` → `Path("Series001")`
- `"Coll A/Series001"` → `Path("Coll A/Series001")`
- `"A/B/C/Series001"` → `Path("A/B/C/Series001")`
- `'Coll:bad*/Series?'` → each component sanitized, `/` preserved
- `"../escape"` → `Path("escape")` (escape component dropped)
- `"/leading"` → `Path("leading")` (empty leading component dropped)

Integration test that runs the CLI against a fixture LIF containing series
in nested collections and asserts the resulting directory tree matches the
LIF's structure.

## Out of scope

- Windows reserved component names (CON, PRN, etc.). Current code does not
  handle these and this change does not regress that.
- Collapsing single-collection LIFs into a flat output (no benefit, adds a
  flag).
