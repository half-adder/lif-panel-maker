"""Configuration loading and defaults."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml


DEFAULT_COLORS = ["blue", "green", "red"]


DEFAULT_AUTO_CONTRAST_PERCENTILES = (0.1, 99.9)


@dataclass
class Config:
    """Configuration for figure generation."""

    colors: list[str] = field(default_factory=lambda: DEFAULT_COLORS.copy())
    color_overrides: dict[str, str] = field(default_factory=dict)
    dpi: int = 300
    font_size: int = 12
    scale_bar_height: int = 4
    background: str = "black"
    auto_contrast_percentiles: Optional[tuple[float, float]] = None
    channels: Optional[list[str]] = None
    zstack: Optional[str] = None
    per_slice_norm: Optional[bool] = None
    show_metadata: Optional[bool] = None
    collections: dict[str, dict] = field(default_factory=dict)
    series: dict[str, dict] = field(default_factory=dict)
    max_memory_fraction: float = 0.75

    def get_color(self, channel_name: str, index: int) -> str:
        """Get color for a channel, checking overrides first."""
        if channel_name in self.color_overrides:
            return self.color_overrides[channel_name]
        if index < len(self.colors):
            return self.colors[index]
        return "gray"

    def resolve_for(
        self,
        collection_key: str,
        series_name: Optional[str] = None,
    ) -> "Config":
        """Return a new Config with the per-collection block applied.

        Per-collection fields override base fields. If ``series_name`` is given
        and matches a key in ``self.series``, that block is applied last on top
        of the per-collection block, field-by-field. ``color_overrides`` merges
        as a dict union across all three layers (base, collection, series),
        with later layers winning. Fields not set in a layer fall through to
        the next-lower layer."""
        block = self.collections.get(collection_key, {}) or {}
        sblock = self.series.get(series_name, {}) if series_name is not None else {}
        sblock = sblock or {}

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

        return Config(
            colors=list(self.colors),
            color_overrides=color_overrides,
            dpi=sblock.get("dpi", block.get("dpi", self.dpi)),
            font_size=sblock.get("font_size", block.get("font_size", self.font_size)),
            scale_bar_height=sblock.get(
                "scale_bar_height", block.get("scale_bar_height", self.scale_bar_height)
            ),
            background=sblock.get("background", block.get("background", self.background)),
            auto_contrast_percentiles=auto_contrast_percentiles,
            channels=channels,
            zstack=sblock.get("zstack", block.get("zstack", self.zstack)),
            per_slice_norm=sblock.get(
                "per_slice_norm", block.get("per_slice_norm", self.per_slice_norm)
            ),
            show_metadata=sblock.get(
                "show_metadata", block.get("show_metadata", self.show_metadata)
            ),
            collections=self.collections,  # carry through unchanged
            series=self.series,  # carry through unchanged
        )


def load_config(config_path: Optional[Path]) -> Config:
    """Load config from YAML file or return defaults."""
    if config_path is None:
        return Config()

    if not config_path.exists():
        return Config()

    with open(config_path) as f:
        data = yaml.safe_load(f) or {}

    color_overrides = data.get("colors", {})

    # Parse auto_contrast_percentiles from config if present
    auto_contrast_percentiles = None
    if "auto_contrast_percentiles" in data:
        pct = data["auto_contrast_percentiles"]
        if isinstance(pct, list) and len(pct) == 2:
            auto_contrast_percentiles = (float(pct[0]), float(pct[1]))

    channels_raw = data.get("channels")
    if isinstance(channels_raw, str):
        channels = [c.strip() for c in channels_raw.split(",") if c.strip()]
    elif isinstance(channels_raw, list):
        channels = [str(c).strip() for c in channels_raw]
    else:
        channels = None

    collections_raw = data.get("collections", {}) or {}
    if not isinstance(collections_raw, dict):
        raise ValueError("'collections' must be a mapping")

    series_raw = data.get("series", {}) or {}
    if not isinstance(series_raw, dict):
        raise ValueError("'series' must be a mapping")

    return Config(
        color_overrides=color_overrides,
        dpi=data.get("dpi", 300),
        font_size=data.get("font_size", 12),
        scale_bar_height=data.get("scale_bar_height", 4),
        background=data.get("background", "black"),
        auto_contrast_percentiles=auto_contrast_percentiles,
        channels=channels,
        zstack=data.get("zstack"),
        per_slice_norm=data.get("per_slice_norm"),
        show_metadata=data.get("show_metadata"),
        collections=collections_raw,
        series=series_raw,
        max_memory_fraction=_validated_memory_fraction(
            data.get("max_memory_fraction", 0.75)
        ),
    )


def _validated_memory_fraction(value: float | int | str) -> float:
    fraction = float(value)
    if not 0 < fraction <= 1:
        raise ValueError(
            f"max_memory_fraction must be in (0, 1]; got {fraction}"
        )
    return fraction
