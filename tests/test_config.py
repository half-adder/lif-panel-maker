"""Tests for config module."""

import pytest

from lif_figure.config import Config, load_config


def test_config_defaults():
    """Config should have sensible defaults."""
    config = Config()

    assert config.colors == ["blue", "green", "red"]
    assert config.dpi == 300
    assert config.font_size == 12
    assert config.scale_bar_height == 4
    assert config.background == "black"


def test_config_color_override():
    """Config should allow color overrides by channel name."""
    config = Config(color_overrides={"DAPI": "cyan", "GFP": "lime"})

    assert config.get_color("DAPI", 0) == "cyan"
    assert config.get_color("GFP", 1) == "lime"
    assert config.get_color("mCherry", 2) == "red"  # falls back to positional


def test_load_config_returns_defaults_when_no_file():
    """load_config should return defaults when no config file exists."""
    config = load_config(None)

    assert config.dpi == 300


def test_load_config_from_yaml(tmp_path):
    """load_config should load values from YAML file."""
    config_file = tmp_path / "config.yaml"
    config_file.write_text("""
colors:
  DAPI: cyan
dpi: 150
background: white
""")

    config = load_config(config_file)

    assert config.dpi == 150
    assert config.background == "white"
    assert config.get_color("DAPI", 0) == "cyan"


def test_config_max_memory_fraction_default():
    assert Config().max_memory_fraction == 0.75


def test_load_config_parses_max_memory_fraction(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("max_memory_fraction: 0.5\n")
    cfg = load_config(config_file)
    assert cfg.max_memory_fraction == 0.5


def test_load_config_rejects_out_of_range_memory_fraction(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("max_memory_fraction: 1.5\n")
    with pytest.raises(ValueError, match="max_memory_fraction"):
        load_config(config_file)


def test_load_config_rejects_zero_memory_fraction(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("max_memory_fraction: 0\n")
    with pytest.raises(ValueError, match="max_memory_fraction"):
        load_config(config_file)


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


def test_resolve_for_one_arg_still_works():
    base = Config(channels=["A"], collections={"1": {"channels": "X,Y"}})
    # Single-arg form (no series_name) means: skip the series-layer overlay.
    resolved = base.resolve_for("1")
    assert resolved.channels == ["X", "Y"]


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
    config_file = tmp_path / "config.yaml"
    config_file.write_text("series:\n  - just_a_list\n")
    with pytest.raises(ValueError, match="series.*mapping"):
        load_config(config_file)
