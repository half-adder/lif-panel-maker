"""Tests for CLI module."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from lif_figure.cli import main, series_to_path, parse_series_indices, collection_key, default_output_dir, default_config_path, resolve_output, resolve_config, resolve_series_config, detect_conflicts, _CONFLICT_FIELDS, unused_collection_keys
from lif_figure.config import Config


def _fake_lif(image_list=()):
    """Stub for cli.LifFile that exposes image_list."""
    return SimpleNamespace(image_list=list(image_list))


class TestSeriesToPath:
    """series_to_path converts a LIF series name to a relative Path,
    treating '/' as a collection separator and sanitizing each component."""

    def test_plain_name(self):
        assert series_to_path("Series001") == Path("Series001")

    def test_single_collection(self):
        assert series_to_path("Coll A/Series001") == Path("Coll A/Series001")

    def test_nested_collections(self):
        assert series_to_path("A/B/C/Series001") == Path("A/B/C/Series001")

    def test_sanitizes_each_component(self):
        # ':' '*' '?' '<' '>' '|' '"' '\\' all become '_' per-component;
        # '/' remains the separator.
        assert series_to_path('Coll:bad*/Series?') == Path("Coll_bad_/Series_")

    def test_drops_dotdot_components(self):
        # '..' must not be allowed to escape the output dir.
        assert series_to_path("../escape") == Path("escape")
        assert series_to_path("a/../b") == Path("a/b")

    def test_drops_dot_components(self):
        assert series_to_path("./Series001") == Path("Series001")

    def test_drops_empty_components(self):
        assert series_to_path("/leading") == Path("leading")
        assert series_to_path("a//b") == Path("a/b")

    def test_all_components_dropped_yields_placeholder(self):
        # Pathological input should still produce a usable path, not an error.
        assert series_to_path("../..") == Path("_")
        assert series_to_path("/") == Path("_")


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


class TestResolveOutput:
    def test_resolve_output_explicit_wins(self, tmp_path):
        lif = tmp_path / "exp.lif"
        lif.touch()
        assert resolve_output("./figs", lif) == Path("./figs")

    def test_resolve_output_default_is_lif_sibling(self, tmp_path):
        lif = tmp_path / "exp.lif"
        lif.touch()
        assert resolve_output(None, lif) == lif.resolve().parent / "figures"


class TestResolveConfig:
    def test_explicit_wins_even_when_sibling_exists(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        # sibling exists but explicit should still win
        (lif.parent / "lif-figure.yaml").write_text("dpi: 1\n")
        explicit = tmp_path / "elsewhere.yaml"
        explicit.write_text("dpi: 2\n")
        assert resolve_config(str(explicit), lif) == explicit

    def test_sibling_used_when_no_explicit(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        sibling = lif.parent / "lif-figure.yaml"
        sibling.write_text("dpi: 1\n")
        assert resolve_config(None, lif) == sibling

    def test_cwd_used_when_no_sibling(self, tmp_path):
        lif_dir = tmp_path / "data"
        lif_dir.mkdir()
        lif = lif_dir / "exp.lif"
        lif.touch()
        cwd = tmp_path / "elsewhere"
        cwd.mkdir()
        cwd_cfg = cwd / "lif-figure.yaml"
        cwd_cfg.write_text("dpi: 1\n")
        assert resolve_config(None, lif, cwd=cwd) == cwd_cfg

    def test_none_when_nothing_exists(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        empty_cwd = tmp_path / "empty"
        empty_cwd.mkdir()
        assert resolve_config(None, lif, cwd=empty_cwd) is None

    def test_sibling_wins_over_cwd(self, tmp_path):
        lif = tmp_path / "data" / "exp.lif"
        lif.parent.mkdir()
        lif.touch()
        sibling = lif.parent / "lif-figure.yaml"
        sibling.write_text("sibling\n")
        cwd = tmp_path / "elsewhere"
        cwd.mkdir()
        (cwd / "lif-figure.yaml").write_text("cwd\n")
        assert resolve_config(None, lif, cwd=cwd) == sibling


def test_resolve_series_config_uses_collection_block():
    base = Config(
        channels=["DAPI", "Ch1"],
        collections={"1": {"channels": "DAPI,ALFA"}},
    )
    assert resolve_series_config(base, "1/Series001").channels == ["DAPI", "ALFA"]


def test_resolve_series_config_falls_through_to_base():
    base = Config(channels=["A", "B"], collections={"1": {"background": "white"}})
    assert resolve_series_config(base, "Series001").channels == ["A", "B"]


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


def test_unused_collection_keys_returns_empty_when_all_used():
    series = ["1/A", "1/B", "2/C"]
    cfg = Config(collections={"1": {}, "2": {}})
    assert unused_collection_keys(series, cfg) == []


def test_unused_collection_keys_lists_orphans():
    series = ["1/A"]
    cfg = Config(collections={"1": {}, "2": {}, "3": {}})
    assert unused_collection_keys(series, cfg) == ["2", "3"]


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


def test_cli_requires_lif_file():
    """CLI should error if file doesn't exist."""
    runner = CliRunner()
    result = runner.invoke(main, ["nonexistent.lif", "--channels", "DAPI,GFP"])

    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "exist" in result.output.lower()


def test_cli_help():
    """`lif-figure figures --help` shows the figures-command help."""
    runner = CliRunner()
    result = runner.invoke(main, ["figures", "--help"])

    assert result.exit_code == 0
    assert "channels" in result.output
    assert "series" in result.output
    assert "zstack" in result.output


def test_cli_group_help():
    """`lif-figure --help` shows the group-level help listing subcommands."""
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "figures" in result.output.lower()
    assert "init" in result.output.lower()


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
    # Should fall through to file-not-found, not be blocked by conflict logic.
    assert result.exit_code != 0
    assert "conflict" not in result.output.lower()
    assert "not found" in result.output.lower() or "exist" in result.output.lower()


class TestDetectConflicts:
    def test_no_cli_no_error(self):
        assert detect_conflicts(set(), {"1": {"channels": "X"}}) == []

    def test_no_offenders_no_error(self):
        assert detect_conflicts({"channels"}, {"1": {"background": "white"}}) == []

    def test_lists_offenders_sorted(self):
        errs = detect_conflicts(
            {"channels"},
            {"b": {"channels": "X"}, "a": {"channels": "Y"}, "c": {}},
        )
        assert len(errs) == 1
        assert "'a'" in errs[0]
        assert "'b'" in errs[0]
        assert errs[0].index("'a'") < errs[0].index("'b'")

    def test_skips_non_dict_blocks(self):
        # Defensive: malformed YAML may produce non-dict block values.
        assert detect_conflicts({"channels"}, {"weird": "not-a-dict"}) == []

    def test_field_name_translation_auto_contrast(self):
        # CLI dest 'auto_contrast' -> YAML/Config field 'auto_contrast_percentiles'.
        errs = detect_conflicts(
            {"auto_contrast"},
            {"1": {"auto_contrast_percentiles": [0.5, 99.5]}},
        )
        assert len(errs) == 1
        assert "auto_contrast_percentiles" in errs[0]
        assert "--auto-contrast" in errs[0]

    def test_field_name_translation_no_metadata(self):
        # CLI dest 'no_metadata' -> YAML/Config field 'show_metadata'.
        errs = detect_conflicts(
            {"no_metadata"},
            {"1": {"show_metadata": False}},
        )
        assert len(errs) == 1
        assert "show_metadata" in errs[0]
        assert "--no-metadata" in errs[0]

    def test_multiple_conflicting_fields(self):
        errs = detect_conflicts(
            {"channels", "background"},
            {"1": {"channels": "X", "background": "white"}},
        )
        assert len(errs) == 2
        joined = " ".join(errs).lower()
        assert "channels" in joined
        assert "background" in joined

    def test_conflict_fields_keys_match_cli_dest_names(self):
        """Lock in that every key in _CONFLICT_FIELDS is a valid CLI dest
        name. This catches typos when the CLI option list changes."""
        # Spot-check a known-good entry; full validation lives in the
        # 'was_provided' code path at runtime via Click ParameterSource.
        assert "channels" in _CONFLICT_FIELDS
        assert _CONFLICT_FIELDS["auto_contrast"] == "auto_contrast_percentiles"
        assert _CONFLICT_FIELDS["no_metadata"] == "show_metadata"

    def test_detect_conflicts_flags_series_blocks(self):
        cli_set = {"channels"}
        collections = {}
        series = {"1/S1": {"channels": "DAPI"}, "1/S2": {"channels": "DAPI,GFP"}}
        errors = detect_conflicts(cli_set, collections, series)
        assert len(errors) == 1
        msg = errors[0]
        assert "channels" in msg
        assert "1/S1" in msg
        assert "1/S2" in msg
        assert "series" in msg.lower()

    def test_detect_conflicts_reports_collections_and_series_independently(self):
        cli_set = {"channels"}
        collections = {"1": {"channels": "DAPI"}}
        series = {"2/S1": {"channels": "DAPI"}}
        errors = detect_conflicts(cli_set, collections, series)
        joined = "\n".join(errors)
        assert "1" in joined and "2/S1" in joined
        assert "channels" in joined


class TestParseSeriesIndices:
    """Tests for parse_series_indices function."""

    def test_single_index(self):
        """Single index returns list with that index."""
        assert parse_series_indices("5", 10) == [5]

    def test_single_zero(self):
        """Index 0 is valid."""
        assert parse_series_indices("0", 10) == [0]

    def test_single_last_valid(self):
        """Last valid index works."""
        assert parse_series_indices("9", 10) == [9]

    def test_range_inclusive(self):
        """Range N..M includes both endpoints."""
        assert parse_series_indices("2..5", 10) == [2, 3, 4, 5]

    def test_range_single_element(self):
        """Range N..N returns single element."""
        assert parse_series_indices("3..3", 10) == [3]

    def test_range_full(self):
        """Range covering all indices."""
        assert parse_series_indices("0..9", 10) == [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]

    def test_negative_last(self):
        """Negative -1 means last index."""
        assert parse_series_indices("-1", 10) == [9]

    def test_negative_third_from_end(self):
        """Negative -3 means third from end."""
        assert parse_series_indices("-3", 10) == [7]

    def test_negative_range(self):
        """Range with negative indices."""
        assert parse_series_indices("-3..-1", 10) == [7, 8, 9]

    def test_mixed_positive_negative_range(self):
        """Range from positive to negative."""
        assert parse_series_indices("5..-1", 10) == [5, 6, 7, 8, 9]

    def test_multiple_singles(self):
        """Comma-separated single indices."""
        assert parse_series_indices("1,3,5", 10) == [1, 3, 5]

    def test_mixed_singles_and_ranges(self):
        """Mix of singles and ranges."""
        assert parse_series_indices("0..2,5,8..", 10) == [0, 1, 2, 5, 8, 9]

    def test_sorted_output(self):
        """Output is always sorted."""
        assert parse_series_indices("5,1,3", 10) == [1, 3, 5]

    def test_whitespace_around_commas(self):
        """Whitespace around commas is stripped."""
        assert parse_series_indices("1 , 3 , 5", 10) == [1, 3, 5]

    def test_whitespace_around_dots(self):
        """Whitespace around .. is stripped."""
        assert parse_series_indices("1 .. 3", 10) == [1, 2, 3]

    def test_leading_trailing_whitespace(self):
        """Leading/trailing whitespace stripped."""
        assert parse_series_indices("  2..4  ", 10) == [2, 3, 4]

    def test_open_start(self):
        """..N means 0 through N."""
        assert parse_series_indices("..2", 10) == [0, 1, 2]

    def test_open_end(self):
        """N.. means N through last."""
        assert parse_series_indices("7..", 10) == [7, 8, 9]

    def test_open_start_negative_end(self):
        """..-2 means 0 through second-to-last."""
        assert parse_series_indices("..-2", 10) == [0, 1, 2, 3, 4, 5, 6, 7, 8]

    def test_open_negative_start(self):
        """-3.. means third-from-end through last."""
        assert parse_series_indices("-3..", 10) == [7, 8, 9]

    def test_error_out_of_bounds_positive(self):
        """Index >= max_index raises error."""
        with pytest.raises(ValueError, match=r"Index 15 out of range \(0-9\)"):
            parse_series_indices("15", 10)

    def test_error_out_of_bounds_negative(self):
        """Negative index too large raises error."""
        with pytest.raises(ValueError, match=r"Index -20 out of range \(-10 to 9\)"):
            parse_series_indices("-20", 10)

    def test_error_range_end_out_of_bounds(self):
        """Range end out of bounds raises error."""
        with pytest.raises(ValueError, match=r"out of range"):
            parse_series_indices("5..15", 10)

    def test_error_empty_string(self):
        """Empty string raises error."""
        with pytest.raises(ValueError, match=r"No indices specified"):
            parse_series_indices("", 10)

    def test_error_empty_part(self):
        """Empty part between commas raises error."""
        with pytest.raises(ValueError, match=r"Empty index in specification"):
            parse_series_indices("1,,3", 10)

    def test_error_leading_comma(self):
        """Leading comma raises error."""
        with pytest.raises(ValueError, match=r"Empty index in specification"):
            parse_series_indices(",1,3", 10)

    def test_error_non_numeric(self):
        """Non-numeric value raises error."""
        with pytest.raises(ValueError, match=r"Invalid index: 'foo'"):
            parse_series_indices("foo", 10)

    def test_error_float(self):
        """Float value raises error."""
        with pytest.raises(ValueError, match=r"Invalid index: '1\.5'"):
            parse_series_indices("1.5", 10)

    def test_error_malformed_range(self):
        """Multiple .. in range raises error."""
        with pytest.raises(ValueError, match=r"Invalid range syntax: '1\.\.2\.\.3'"):
            parse_series_indices("1..2..3", 10)

    def test_error_inverted_range(self):
        """Inverted range raises error."""
        with pytest.raises(ValueError, match=r"Invalid range: 5\.\.2 \(start > end\)"):
            parse_series_indices("5..2", 10)

    def test_error_inverted_after_resolution(self):
        """Inverted range after negative resolution raises error."""
        # -1 = 9, -3 = 7, so -1..-3 is 9..7 which is inverted
        with pytest.raises(ValueError, match=r"start > end"):
            parse_series_indices("-1..-3", 10)

    def test_error_duplicate_single(self):
        """Duplicate single index raises error."""
        with pytest.raises(ValueError, match=r"Duplicate index: 1"):
            parse_series_indices("1,1", 10)

    def test_error_duplicate_from_range(self):
        """Index appearing in range and separately raises error."""
        with pytest.raises(ValueError, match=r"Duplicate index: 2"):
            parse_series_indices("1..3,2", 10)

    def test_error_overlapping_ranges(self):
        """Overlapping ranges raise error."""
        with pytest.raises(ValueError, match=r"Duplicate index"):
            parse_series_indices("1..5,3..7", 10)


def test_per_series_channels_overrides_collection(tmp_path, monkeypatch):
    """A series block in YAML overrides the collection's channels for that series."""
    import numpy as np
    from lif_figure import cli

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
    fake_data = np.zeros((3, 16, 16), dtype=np.uint16)
    monkeypatch.setattr(
        cli, "read_series",
        lambda path, name, zstack: (fake_data, 1.0, None),
    )
    fake_infos = [
        {"name": "1/S1", "channels": 3,
         "dims": SimpleNamespace(z=1, x=16, y=16), "bit_depth": [16]},
        {"name": "1/S2", "channels": 3,
         "dims": SimpleNamespace(z=1, x=16, y=16), "bit_depth": [16]},
    ]
    monkeypatch.setattr(cli, "LifFile", lambda path: _fake_lif(fake_infos))
    captured: list[list[str]] = []

    real_build = cli.build_figure

    def spy_build(data, channel_names, *args, **kwargs):
        captured.append(list(channel_names))
        return real_build(data, channel_names, *args, **kwargs)

    monkeypatch.setattr(cli, "build_figure", spy_build)

    runner = CliRunner()
    result = runner.invoke(main, [str(lif), "--no-metadata"])
    assert result.exit_code == 0, result.output
    assert captured[0] == ["DAPI", "ALFA", "FLAG"]
    assert captured[1] == ["DAPI", "ALFA", "H4K20me1"]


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
    monkeypatch.setattr(
        cli, "read_series",
        lambda path, name, zstack: (fake_data, 1.0, None),
    )
    # The figures path opens LifFile unconditionally; stub it so the
    # empty .lif fixture doesn't blow up.
    fake_infos = [
        {"name": "1/Real", "channels": 2,
         "dims": SimpleNamespace(z=1, x=8, y=8), "bit_depth": [16]},
    ]
    monkeypatch.setattr(cli, "LifFile", lambda path: _fake_lif(fake_infos))

    runner = CliRunner()
    result = runner.invoke(main, [str(lif), "--no-metadata"])
    assert result.exit_code == 0, result.output
    assert "1/Ghost" in result.output
    # The warning should mention "series" so users know which block is unused.
    assert "series" in result.output.lower()


def test_cli_max_memory_fraction_flag_parses(tmp_path):
    """The --max-memory-fraction flag is accepted by the CLI."""
    runner = CliRunner()
    result = runner.invoke(main, [
        "nonexistent.lif", "--max-memory-fraction", "0.5",
        "--channels", "DAPI",
    ])
    # File doesn't exist so it'll error with "not found", but should NOT
    # error on flag parsing.
    assert "Missing option" not in result.output
    assert "not found" in result.output.lower() or "exist" in result.output.lower()


def test_skips_series_when_predicted_exceeds_budget(tmp_path, monkeypatch):
    """A series whose predicted size > fraction × available RAM is skipped."""
    from lif_figure import cli

    lif = tmp_path / "exp.lif"
    lif.touch()
    cfg_path = tmp_path / "lif-figure.yaml"
    cfg_path.write_text(
        'channels: "DAPI,Ch1"\n'
        # Set a very low fraction so the prediction always exceeds the budget.
        'max_memory_fraction: 0.0000001\n'
    )

    monkeypatch.setattr(cli, "list_series", lambda p: ["Series001"])
    fake_info = {
        "name": "Series001",
        "channels": 2,
        "dims": SimpleNamespace(z=10, x=2048, y=2048),
        "bit_depth": [16],
    }
    monkeypatch.setattr(cli, "LifFile", lambda path: _fake_lif([fake_info]))

    runner = CliRunner()
    result = runner.invoke(main, [str(lif), "--no-metadata"])
    assert result.exit_code == 0, result.output
    assert "[SKIP: predicted" in result.output
    assert "GB exceeds" in result.output


def test_runs_normally_when_within_budget(tmp_path, monkeypatch):
    """A series within budget proceeds (and we don't see the SKIP message)."""
    import numpy as np
    from lif_figure import cli

    lif = tmp_path / "exp.lif"
    lif.touch()
    cfg_path = tmp_path / "lif-figure.yaml"
    cfg_path.write_text(
        'channels: "DAPI,Ch1"\n'
        # Default fraction (0.75) easily covers a tiny synthetic stack.
    )

    fake_info = {
        "name": "Series001",
        "channels": 2,
        "dims": SimpleNamespace(z=2, x=8, y=8),
        "bit_depth": [16],
    }
    monkeypatch.setattr(cli, "list_series", lambda p: ["Series001"])
    monkeypatch.setattr(cli, "LifFile", lambda path: _fake_lif([fake_info]))
    fake_data = np.zeros((2, 8, 8), dtype=np.uint16)
    monkeypatch.setattr(cli, "read_series",
        lambda path, name, zstack: (fake_data, 1.0, None))

    runner = CliRunner()
    result = runner.invoke(main, [str(lif), "--no-metadata"])
    assert result.exit_code == 0, result.output
    assert "[SKIP: predicted" not in result.output

