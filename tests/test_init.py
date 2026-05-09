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


def test_scaffold_output_is_valid_yaml():
    """The scaffold output round-trips through yaml.safe_load."""
    import yaml

    yaml_text = scaffold_yaml(
        lif_name="x.lif",
        today=date(2026, 5, 8),
        series_to_channel_count=[
            ("1/A", 3),
            ("1/B", 3),
            ("2/C", 2),
        ],
    )
    parsed = yaml.safe_load(yaml_text)
    assert parsed["collections"]["1"]["channels"] == "DAPI,Ch1,Ch2"
    assert parsed["collections"]["2"]["channels"] == "DAPI,Ch1"


def test_scaffold_handles_special_characters_in_key():
    """Keys containing YAML-significant characters must be safely escaped."""
    import yaml

    yaml_text = scaffold_yaml(
        lif_name="x.lif",
        today=date(2026, 5, 8),
        series_to_channel_count=[
            ('a"b/S1', 2),
            ('c\\d/S2', 2),
        ],
    )
    parsed = yaml.safe_load(yaml_text)
    assert 'a"b' in parsed["collections"]
    assert 'c\\d' in parsed["collections"]
    assert parsed["collections"]['a"b']["channels"] == "DAPI,Ch1"
    assert parsed["collections"]['c\\d']["channels"] == "DAPI,Ch1"


from pathlib import Path

import pytest
from click.testing import CliRunner

from lif_figure.cli import main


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


def test_init_errors_on_empty_lif(tmp_path, monkeypatch):
    """An LIF with no series should error with a clear message."""
    lif = tmp_path / "exp.lif"
    lif.touch()

    from lif_figure import cli
    monkeypatch.setattr(cli, "list_series", lambda p: [])

    runner = CliRunner()
    result = runner.invoke(main, ["init", str(lif)])

    assert result.exit_code != 0
    assert "no series" in result.output.lower()
