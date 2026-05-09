# lif-figure

Generate publication-ready figure panels from Leica LIF microscopy files.

## Features

- **Multichannel Figure Panels**: Grayscale channel panels with color merge
- **Automatic Scale Bars**: Calculated from LIF metadata with nice round numbers
- **Channel Labels**: Customizable labels for each panel
- **Z-Stack Support**: Max projection, individual frames, or range selection
- **Auto-Contrast**: Optional percentile-based intensity normalization
- **Metadata Table**: Acquisition parameters displayed below figures
- **PDF Output**: Vector graphics suitable for publication

## Installation

### Prerequisites: Install uv

lif-figure uses [uv](https://docs.astral.sh/uv/), a fast Python package manager that handles dependencies automatically. If you don't have uv installed, run:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Or see the [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/) for other methods (Homebrew, Windows, etc.).

**Why uv?** It automatically manages Python versions and dependencies, so you don't need to worry about virtual environments or package conflicts. Just run the commands below and everything works.

### Run without installing

```bash
uvx --from git+https://github.com/half-adder/lif-figure lif-figure input.lif --channels "DAPI,GFP,mCherry"
```

### Install as a tool

```bash
uv tool install git+https://github.com/half-adder/lif-figure
lif-figure input.lif --channels "DAPI,GFP,mCherry"
```

### Updating

To get the latest version after installation:

```bash
uv tool upgrade lif-figure
```

## Usage

```bash
lif-figure input.lif --channels "DAPI,GFP,mCherry"
```

This processes all series in the LIF file and outputs PDF figures to `<lif-dir>/figures/` (a `figures/` directory next to the input LIF file).

**Important:** All series in the LIF file are expected to contain the same channels in the same order. The `--channels` argument defines the labels applied to each channel by index (first name = channel 0, second = channel 1, etc.). Series with a different number of channels will be skipped.

### Options

```bash
lif-figure input.lif \
    --channels "DAPI,GFP,mCherry" \
    --series "Image1,Image2" \
    --output ./output \
    --zstack max \
    --auto-contrast \
    --config lif-figure.yaml
```

| Option | Short | Description |
|--------|-------|-------------|
| `--channels` | `-c` | Channel names, comma-separated (required unless set in YAML) |
| `--series` | `-s` | Series to process, comma-separated (default: all) |
| `--series-index` | `-si` | Series indices: `5`, `2..5`, `-1`, `3..`, `..3` (0-indexed) |
| `--output` | `-o` | Output directory (default: `<lif-dir>/figures/`) |
| `--zstack` | `-z` | Z-stack mode: `max`, `max:START-END`, `frames` (default: `max`) |
| `--config` | | YAML config file path |
| `--auto-contrast` | `-a` | Enable auto-contrast (optional: `LOW,HIGH` percentiles) |
| `--no-metadata` | | Hide acquisition metadata table |
| `--per-slice-norm` | | Normalize each Z-slice independently (default: across stack) |
| `--background` | `-bg` | Background color: black, white, transparent, or any color (default: black) |

### Z-Stack Modes

- `max` - Maximum intensity projection across all Z slices
- `max:5-15` - Max projection of Z slices 5 through 15
- `frames` - Output each Z slice as a separate PDF
- `rows` - All Z slices as rows in a single PDF (with Z-position labels)

When using `frames` or `rows` mode, intensity normalization is computed across the entire Z-stack by default. This ensures consistent brightness across slices, allowing you to compare intensity between Z positions. Use `--per-slice-norm` if you want each slice normalized independently.

### Scaffolding a config from a LIF

`lif-figure init INPUT.lif` inspects a LIF file and writes a starter
`lif-figure.yaml` next to it (default: `<lif-dir>/lif-figure.yaml`).
The scaffold groups series by collection and emits a `channels:`
placeholder of the right channel count for each.

```bash
lif-figure init data/exp.lif             # writes data/lif-figure.yaml
lif-figure init data/exp.lif -o cfg.yaml # custom output
lif-figure init data/exp.lif --force     # overwrite existing
```

You then edit the placeholders to reflect the actual antibodies/dyes
for each collection.

### Configuration File

Create `lif-figure.yaml` next to your LIF file (auto-detected) or specify with `--config`. Config auto-detection order: explicit `--config`, then `<lif-dir>/lif-figure.yaml`, then `./lif-figure.yaml`, then none.

```yaml
# Channel color overrides
colors:
  DAPI: blue
  GFP: green
  mCherry: red

# Figure settings
dpi: 300
font_size: 12
scale_bar_height: 4
background: black

# Auto-contrast percentiles (optional)
auto_contrast_percentiles: [0.1, 99.9]
```

#### Per-collection overrides

When a single LIF contains multiple collections (folders) with different staining, use a `collections:` block to override any config field per collection. Keys are exact collection paths (everything before the last `/` in the series name).

```yaml
# Global defaults (applied unless a collection block overrides)
auto_contrast_percentiles: [0.1, 99.9]

# Per-collection overrides, match by exact collection path
collections:
  "1":
    channels: "DAPI,ALFA (Rb 1:500),H4K20me1 (Mo)"
  "2":
    channels: "DAPI,ALFA (Rb 1:2,500),H4K20me1 (Mo)"
  "3":
    channels: "DAPI,ALFA (Rb 1:500),FLAG (Mo 1:200)"
  "4":
    channels: "DAPI,ALFA (Rb 1:500),FLAG (Mo 1:200)"
    colors:
      FLAG: "yellow"   # only for this collection
```

Notes:
- Keys are exact collection paths (everything before the last `/` in the series name).
- Per-collection settings override globals field-by-field.
- `colors:` (per-collection) merges as a dict union into the global `colors:` map.
- If both `--channels` (CLI) and a `collections.X.channels` block are set, the CLI errors at startup.
- Collection keys with no matching series in the LIF emit a warning.

#### Per-series overrides

For series that diverge from their collection's defaults (different channel counts, or different antibody labels at the same channel index), add a top-level `series:` map keyed by the full series name as it appears in the LIF.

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

Notes:
- Keys are full series names (e.g. `"1/Series003"` for collection-grouped, `"Series010"` for bare). Basename-only keying would be ambiguous when the LIF mixes both.
- Series-level settings override collection-level ones field-by-field. `colors:` dict-unions across global, collection, and series layers.
- If both `--channels` (CLI) and any `series.X.channels` block are set, the CLI errors at startup.
- Series keys with no matching series in the LIF emit a warning.
- `lif-figure init` scaffolds entries for series whose channel count differs from their collection's modal count.

Order of precedence (lowest to highest): defaults, global YAML, CLI flags, collection block, series block.

### Memory budget

Before reading each series, `lif-figure` predicts its in-RAM cost from the LIF metadata and skips it if the prediction exceeds a configurable fraction of currently-available system RAM:

```
[SKIP: predicted 8.2 GB exceeds 75.0% of available RAM (9.4 GB)]
```

Tune the fraction via `--max-memory-fraction 0.5` or in YAML:

```yaml
max_memory_fraction: 0.5  # default 0.75; must be in (0, 1]
```

`max` mode streams Z slices, so its memory budget is roughly two slices regardless of stack depth. `frames` and `rows` modes hold the full `(Z, C, H, W)` stack, so a series that streams fine in `max` may still skip in `rows`. Switch modes if you hit a SKIP and the data isn't actually too big — the budget is real-RAM-aware, not LIF-size-aware.

### Default output paths

- Without `--output`, figures go to `<lif-dir>/figures/` (a sibling of the LIF file), not `./figures/`.
- Config auto-detection order: explicit `--config`, then `<lif-dir>/lif-figure.yaml`, then `./lif-figure.yaml`, then none.

## Output

Each series produces a PDF with:
- Individual grayscale panels for each channel (labeled)
- Color merge panel
- Scale bar with measurement
- Acquisition metadata table (optional)

> **Warning: Verify Metadata Accuracy**
>
> The acquisition metadata (objective, zoom, pixel size, etc.) is extracted from Leica's proprietary LIF format, which stores information in a complex and poorly documented XML structure. While we attempt to parse this correctly, **values may be inaccurate or misinterpreted**. Always verify critical measurements against your microscope's settings before publication.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, testing, and code style.

## License

MIT
