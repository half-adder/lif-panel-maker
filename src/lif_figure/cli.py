"""Command-line interface for lif-figure."""

import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Optional

import click
import matplotlib.pyplot as plt
import psutil

from lif_figure.config import Config, load_config, DEFAULT_AUTO_CONTRAST_PERCENTILES
from lif_figure.reader import (
    list_series,
    read_series,
    extract_series_metadata,
    predict_series_bytes,
    LifFile,
)
from lif_figure.figure import build_figure, build_rows_figure, compute_normalization_ranges
from lif_figure.init import collection_key, read_channel_counts, scaffold_yaml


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


def resolve_series_config(
    base: Config,
    series_name: str,
) -> Config:
    """Return the effective Config for one series.

    Starts from ``base`` (which already has CLI overrides applied) and layers
    the per-collection block, then the per-series block, on top."""
    return base.resolve_for(collection_key(series_name), series_name)


# Mapping: CLI flag dest name -> field name in collection block.
_CONFLICT_FIELDS = {
    "channels": "channels",
    "background": "background",
    "zstack": "zstack",
    "per_slice_norm": "per_slice_norm",
    "auto_contrast": "auto_contrast_percentiles",
    "no_metadata": "show_metadata",
}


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


def unused_collection_keys(series_names: list[str], cfg: Config) -> list[str]:
    """Return sorted list of collection keys defined in cfg but unused by any
    series. A config may be shared across multiple LIFs, so unused keys warn
    rather than error."""
    used = {collection_key(s) for s in series_names}
    return sorted(k for k in cfg.collections if k not in used)


def unused_series_keys(series_names: list[str], cfg: Config) -> list[str]:
    """Return sorted list of series keys defined in cfg.series but not present
    in series_names."""
    used = set(series_names)
    return sorted(k for k in cfg.series if k not in used)


def default_output_dir(lif_path: Path) -> Path:
    return lif_path.resolve().parent / "figures"


def default_config_path(lif_path: Path) -> Path:
    return lif_path.resolve().parent / "lif-figure.yaml"


def resolve_output(explicit: Optional[str], lif_path: Path) -> Path:
    return Path(explicit).expanduser() if explicit else default_output_dir(lif_path)


def resolve_config(
    explicit: Optional[str],
    lif_path: Path,
    cwd: Optional[Path] = None,
) -> Optional[Path]:
    """Resolve which config file to use.

    Precedence: explicit --config > <lif-dir>/lif-figure.yaml > ./lif-figure.yaml > None.
    """
    if explicit:
        return Path(explicit).expanduser()
    sibling = default_config_path(lif_path)
    if sibling.exists():
        return sibling
    cwd_default = (cwd or Path(".")) / "lif-figure.yaml"
    if cwd_default.exists():
        return cwd_default
    return None


def series_to_path(series_name: str) -> Path:
    """Convert a series name to a relative Path.

    LIF series names may include collection prefixes separated by '/',
    e.g. 'Experiment A/Subgroup/Series001'. Each '/' becomes a directory
    boundary; each component is sanitized for the filesystem. Empty,
    '.', and '..' components are dropped to keep paths inside the
    output dir.
    """
    parts = [
        re.sub(r'[\\:*?"<>|]', "_", p)
        for p in series_name.split("/")
        if p and p not in {".", ".."}
    ]
    return Path(*parts) if parts else Path("_")


def save_figure(fig, output_file: Path, background: str) -> None:
    """Save figure with proper background handling."""
    is_transparent = background.lower() == "transparent"
    facecolor = "none" if is_transparent else background
    fig.savefig(
        output_file,
        format="pdf",
        bbox_inches="tight",
        facecolor=facecolor,
        transparent=is_transparent,
    )


def parse_series_indices(spec: str, max_index: int) -> list[int]:
    """Parse index specification like '0..2,5,8..' into [0,1,2,5,8,9].

    Supports:
    - Single indices: 5
    - Ranges: 2..5 (inclusive)
    - Negative indices: -1 (last), -3 (third from end)
    - Open ranges: ..3 (start to 3), 5.. (5 to end)
    - Mixed: 0..2,5,-1

    Raises ValueError for invalid input.
    """
    spec = spec.strip()
    if not spec:
        raise ValueError("No indices specified")

    def resolve_index(idx_str: str, context: str = "") -> int:
        """Parse and resolve a single index (handles negatives)."""
        idx_str = idx_str.strip()
        try:
            idx = int(idx_str)
        except ValueError:
            raise ValueError(f"Invalid index: '{idx_str}'")

        # Resolve negative indices
        if idx < 0:
            resolved = max_index + idx
            if resolved < 0:
                raise ValueError(f"Index {idx} out of range (-{max_index} to {max_index - 1})")
            return resolved
        else:
            if idx >= max_index:
                raise ValueError(f"Index {idx} out of range (0-{max_index - 1})")
            return idx

    indices = []
    seen = set()

    for part in spec.split(","):
        part = part.strip()

        if not part:
            raise ValueError("Empty index in specification")

        if ".." in part:
            # Range syntax
            segments = part.split("..")
            if len(segments) != 2:
                raise ValueError(f"Invalid range syntax: '{part}'")

            start_str, end_str = segments
            start_str = start_str.strip()
            end_str = end_str.strip()

            # Handle open-ended ranges
            if start_str == "":
                start = 0
            else:
                start = resolve_index(start_str)

            if end_str == "":
                end = max_index - 1
            else:
                end = resolve_index(end_str)

            # Check for inverted range
            if start > end:
                raise ValueError(f"Invalid range: {part.strip()} (start > end)")

            # Add range indices, checking for duplicates
            for i in range(start, end + 1):
                if i in seen:
                    raise ValueError(f"Duplicate index: {i}")
                seen.add(i)
                indices.append(i)
        else:
            # Single index
            idx = resolve_index(part)
            if idx in seen:
                raise ValueError(f"Duplicate index: {idx}")
            seen.add(idx)
            indices.append(idx)

    return sorted(indices)


@click.group(cls=DefaultGroup)
def main() -> None:
    """Generate publication-ready figure panels from LIF files."""


@main.command(name="figures")
@click.argument("input_file", type=click.Path(exists=False))
@click.option(
    "--channels", "-c",
    default=None,
    help="Channel names, comma-separated (e.g., 'DAPI,GFP,mCherry')",
)
@click.option(
    "--series", "-s",
    default=None,
    help="Series to process, comma-separated (default: all)",
)
@click.option(
    "--series-index", "-si",
    default=None,
    help="Series indices (0-indexed): single (5), range (2..5), negative (-1=last), open (3.., ..3). Comma-separated.",
)
@click.option(
    "--output", "-o",
    default=None,
    type=click.Path(),
    help="Output directory (default: <lif-dir>/figures)",
)
@click.option(
    "--zstack", "-z",
    default="max",
    help="Z-stack mode: max, max:START-END, frames, rows (default: max)",
)
@click.option(
    "--config",
    default=None,
    type=click.Path(exists=True),
    help="Optional YAML config file",
)
@click.option(
    "--auto-contrast", "-a",
    "auto_contrast",
    default=None,
    is_flag=False,
    flag_value="default",
    help="Enable auto-contrast (optional: LOW,HIGH percentiles, e.g., '0.5,99.5')",
)
@click.option(
    "--no-metadata",
    is_flag=True,
    default=False,
    help="Hide acquisition metadata table from output",
)
@click.option(
    "--per-slice-norm",
    is_flag=True,
    default=False,
    help="Normalize each Z-slice independently (default: normalize across stack)",
)
@click.option(
    "--background", "-bg",
    default=None,
    help="Background color: black, white, transparent, or any color name/hex (default: black)",
)
@click.option(
    "--max-memory-fraction",
    type=click.FloatRange(0.0, 1.0, min_open=True),
    default=None,
    help="Skip a series if predicted in-RAM size exceeds this fraction of "
         "available system RAM (default: 0.75). Must be in (0, 1].",
)
def figures(
    input_file: str,
    channels: str,
    series: Optional[str],
    series_index: Optional[str],
    output: str,
    zstack: str,
    config: Optional[str],
    auto_contrast: Optional[str],
    no_metadata: bool,
    per_slice_norm: bool,
    background: Optional[str],
    max_memory_fraction: Optional[float],
) -> None:
    """Generate publication-ready figure panels from LIF files.

    Each series produces a PDF with grayscale channel panels and a color merge.
    """
    input_path = Path(input_file).expanduser()

    output_path = resolve_output(output, input_path)

    # Validate and normalize zstack mode
    valid_modes = ["max", "frames", "rows"]
    mode_base = zstack.split(":")[0]  # Handle max:5-15 syntax
    if mode_base == "row":
        zstack = "rows"  # Accept "row" as alias
        mode_base = "rows"
    if mode_base not in valid_modes:
        click.echo(f"Error: Invalid zstack mode: '{zstack}'", err=True)
        click.echo(f"Valid modes: {', '.join(valid_modes)}, max:START-END", err=True)
        sys.exit(1)

    config_path = resolve_config(config, input_path)
    cfg = load_config(config_path)

    # Handle auto-contrast flag
    if auto_contrast is not None:
        if auto_contrast == "default":
            # Use config file value or defaults
            if cfg.auto_contrast_percentiles is None:
                cfg.auto_contrast_percentiles = DEFAULT_AUTO_CONTRAST_PERCENTILES
        else:
            # Parse custom percentiles
            try:
                parts = auto_contrast.split(",")
                if len(parts) != 2:
                    raise ValueError("Expected two values")
                cfg.auto_contrast_percentiles = (float(parts[0]), float(parts[1]))
            except ValueError:
                click.echo(f"Error: Invalid auto-contrast format: '{auto_contrast}'", err=True)
                click.echo("Expected format: LOW,HIGH (e.g., '0.5,99.5')", err=True)
                sys.exit(1)

    # Detect CLI/YAML conflicts: a field set both via CLI and any
    # per-collection block is an error.
    ctx = click.get_current_context()

    def was_provided(name: str) -> bool:
        src = ctx.get_parameter_source(name)
        return src is not None and src.name != "DEFAULT"

    cli_set = {name for name in _CONFLICT_FIELDS if was_provided(name)}
    errors = detect_conflicts(cli_set, cfg.collections, cfg.series)
    if errors:
        for line in errors:
            click.echo(f"Error: {line}", err=True)
        sys.exit(1)

    # Apply CLI flag overrides to the base Config. Channels and background use
    # Click default=None, so `is not None` reliably signals user intent.
    # zstack, per_slice_norm, and show_metadata are resolved per-series inside
    # the loop (see eff_* locals), so CLI values flow through the local
    # variables rather than the Config.
    if channels is not None:
        cfg.channels = [c.strip() for c in channels.split(",") if c.strip()]
    if background is not None:
        cfg.background = background
    if max_memory_fraction is not None:
        cfg.max_memory_fraction = max_memory_fraction

    # Validate input file (after conflict detection, which only depends on
    # YAML content, so config errors surface even when the LIF is missing).
    if not input_path.exists():
        click.echo(f"Error: File not found: {input_file}", err=True)
        sys.exit(1)

    if not input_path.suffix.lower() == ".lif":
        click.echo(f"Error: Not a LIF file: {input_file}", err=True)
        sys.exit(1)

    # Get series to process
    all_series = list_series(input_path)

    # Check mutual exclusivity
    if series and series_index:
        click.echo("Error: Cannot use both --series and --series-index. Use one or the other.", err=True)
        sys.exit(1)

    if series_index:
        try:
            indices = parse_series_indices(series_index, len(all_series))
            series_names = [all_series[i] for i in indices]
        except ValueError as e:
            click.echo(f"Error: {e}", err=True)
            click.echo(f"File contains {len(all_series)} series (indices 0-{len(all_series) - 1}).", err=True)
            sys.exit(1)
    elif series:
        series_names = [s.strip() for s in series.split(",")]
        # Validate series names
        for name in series_names:
            if name not in all_series:
                click.echo(f"Error: Series '{name}' not found in {input_file}", err=True)
                click.echo(f"Available series: {', '.join(all_series)}", err=True)
                sys.exit(1)
    else:
        series_names = all_series

    # Create output directory
    output_path.mkdir(parents=True, exist_ok=True)

    unused = unused_collection_keys(series_names, cfg)
    if unused:
        click.echo(
            f"Warning: collection keys with no matching series: "
            f"{', '.join(repr(k) for k in unused)}",
            err=True,
        )

    unused_s = unused_series_keys(series_names, cfg)
    if unused_s:
        click.echo(
            f"Warning: series keys with no matching series: "
            f"{', '.join(repr(k) for k in unused_s)}",
            err=True,
        )

    click.echo(f"Processing {input_path.name}")

    # Open LIF file for metadata extraction
    lif = LifFile(str(input_path))
    show_metadata = not no_metadata

    # Build name -> info map for the per-series memory budget check.
    info_by_name = {
        info.get("name", f"Series {idx}"): info
        for idx, info in enumerate(lif.image_list)
    }

    # Process each series
    for i, series_name in enumerate(series_names, 1):
        click.echo(f"  Series {i} of {len(series_names)}: \"{series_name}\"", nl=False)

        try:
            series_cfg = resolve_series_config(cfg, series_name)
            if series_cfg.channels is None:
                click.echo(
                    f" [SKIP: no channels configured for series '{series_name}']"
                )
                continue
            channel_names = series_cfg.channels

            # Resolve per-collection / per-series overrides for fields that
            # control the loop's branching and side-effects. CLI flags act as
            # the fallback when the YAML doesn't override.
            eff_zstack = series_cfg.zstack or zstack
            eff_per_slice_norm = (
                series_cfg.per_slice_norm
                if series_cfg.per_slice_norm is not None
                else per_slice_norm
            )
            eff_show_metadata = (
                series_cfg.show_metadata
                if series_cfg.show_metadata is not None
                else show_metadata
            )

            # Memory-budget check: predict in-RAM cost and skip if it
            # exceeds the configured fraction of currently-available RAM.
            info = info_by_name.get(series_name)
            if info is None:
                click.echo(
                    f" [warn: no LIF metadata for {series_name!r}; "
                    f"memory budget check skipped]",
                    nl=False,
                )
            else:
                predicted = predict_series_bytes(info, eff_zstack)
                available = psutil.virtual_memory().available
                budget = int(available * cfg.max_memory_fraction)
                if predicted > budget:
                    click.echo(
                        f" [SKIP: predicted {predicted / 1e9:.1f} GB exceeds "
                        f"{cfg.max_memory_fraction * 100:.1f}% of available RAM "
                        f"({available / 1e9:.1f} GB)]"
                    )
                    continue

            data, pixel_size_um, z_pixel_size_um = read_series(input_path, series_name, eff_zstack)

            # Extract metadata if needed
            metadata = None
            if eff_show_metadata:
                metadata = extract_series_metadata(lif, series_name)

            # Validate channel count
            if data.ndim == 3:  # (C, H, W)
                n_channels = data.shape[0]
            else:  # (Z, C, H, W) for frames/rows mode
                n_channels = data.shape[1]

            if n_channels != len(channel_names):
                click.echo(f" [SKIP: {n_channels} channels, expected {len(channel_names)}]")
                continue

            # Handle different Z-stack modes
            if data.ndim == 3:
                # Single figure (max projection)
                fig = build_figure(
                    data, channel_names, series_cfg, pixel_size_um,
                    metadata=metadata, show_metadata=eff_show_metadata
                )

                output_file = output_path / series_to_path(series_name).with_suffix(".pdf")
                output_file.parent.mkdir(parents=True, exist_ok=True)
                save_figure(fig, output_file, series_cfg.background)
                plt.close(fig)

                click.echo(f" → {output_file}")

            elif eff_zstack == "frames":
                # Separate PDF per Z frame
                subdir = output_path / series_to_path(series_name)
                subdir.mkdir(parents=True, exist_ok=True)

                # Compute stack-wide normalization ranges (unless per-slice)
                norm_ranges = None
                if not eff_per_slice_norm:
                    norm_ranges = compute_normalization_ranges(
                        data, series_cfg.auto_contrast_percentiles
                    )

                for z in range(data.shape[0]):
                    fig = build_figure(
                        data[z], channel_names, series_cfg, pixel_size_um,
                        metadata=metadata, show_metadata=eff_show_metadata,
                        normalization_ranges=norm_ranges,
                    )
                    output_file = subdir / f"z{z:02d}.pdf"
                    save_figure(fig, output_file, series_cfg.background)
                    plt.close(fig)

                click.echo(f" → {subdir}/ ({data.shape[0]} frames)")

            elif eff_zstack == "rows":
                # All Z frames as rows in single PDF
                norm_ranges = None
                if not eff_per_slice_norm:
                    norm_ranges = compute_normalization_ranges(
                        data, series_cfg.auto_contrast_percentiles
                    )

                fig = build_rows_figure(
                    data, channel_names, series_cfg, pixel_size_um,
                    z_pixel_size_um=z_pixel_size_um,
                    metadata=metadata, show_metadata=eff_show_metadata,
                    normalization_ranges=norm_ranges,
                )

                output_file = output_path / series_to_path(series_name).with_suffix(".pdf")
                output_file.parent.mkdir(parents=True, exist_ok=True)
                save_figure(fig, output_file, series_cfg.background)
                plt.close(fig)

                click.echo(f" → {output_file} ({data.shape[0]} rows)")

        except Exception as e:
            click.echo(f" [ERROR: {e}]")
            continue

    click.echo(f"Done. Figures saved to {output_path}/")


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
        today=date.today(),
        series_to_channel_count=list(zip(series_names, counts)),
    )
    output_path.write_text(yaml_text)
    click.echo(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
