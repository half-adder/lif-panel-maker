"""Integration tests for lif-figure CLI."""

import pytest
from unittest.mock import patch, MagicMock
from click.testing import CliRunner
import numpy as np

from lif_figure.cli import main


@pytest.fixture
def mock_lif_data():
    """Create mock LIF file data."""
    # 3 channels, 64x64 pixels
    return np.random.rand(3, 64, 64).astype(np.float32)


@pytest.fixture
def mock_lif_file(tmp_path):
    """Create a fake LIF file path."""
    lif_path = tmp_path / "test.lif"
    lif_path.touch()
    return lif_path


def test_full_pipeline_with_mock(tmp_path, mock_lif_file, mock_lif_data):
    """Test full pipeline from CLI to PDF output."""
    output_dir = tmp_path / "output"

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata:

        mock_list.return_value = ["Sample 1", "Sample 2"]
        mock_read.return_value = (mock_lif_data, 0.5, 0.5)  # pixel_size, z_pixel_size
        mock_lif_class.return_value = MagicMock()
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--channels", "DAPI,GFP,mCherry",
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0
        assert "Done" in result.output

        # Check PDFs were created
        assert (output_dir / "Sample 1.pdf").exists()
        assert (output_dir / "Sample 2.pdf").exists()


def test_series_filter_with_mock(tmp_path, mock_lif_file, mock_lif_data):
    """Test --series flag filters correctly."""
    output_dir = tmp_path / "output"

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata:

        mock_list.return_value = ["Sample 1", "Sample 2", "Sample 3"]
        mock_read.return_value = (mock_lif_data, 0.5, 0.5)
        mock_lif_class.return_value = MagicMock()
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--channels", "DAPI,GFP,mCherry",
            "--series", "Sample 1,Sample 3",
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0

        # Only requested series
        assert (output_dir / "Sample 1.pdf").exists()
        assert not (output_dir / "Sample 2.pdf").exists()
        assert (output_dir / "Sample 3.pdf").exists()


@pytest.fixture
def mock_zstack_data():
    """5 Z-slices, 3 channels, 64x64."""
    return np.random.rand(5, 3, 64, 64).astype(np.float32)


def test_collection_zstack_override_reaches_read_series(tmp_path, mock_lif_file, mock_zstack_data):
    """A YAML collection-level zstack override must be passed to read_series,
    not the CLI default."""
    output_dir = tmp_path / "output"
    config_path = tmp_path / "lif-figure.yaml"
    config_path.write_text(
        "channels: [DAPI, GFP, mCherry]\n"
        "collections:\n"
        "  expA:\n"
        "    zstack: rows\n"
    )

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata:

        mock_list.return_value = ["expA/Sample 1"]
        mock_read.return_value = (mock_zstack_data, 0.5, 0.5)
        mock_lif_class.return_value = MagicMock()
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--config", str(config_path),
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0, result.output
        mock_read.assert_called_once()
        passed_zstack = mock_read.call_args[0][2]
        assert passed_zstack == "rows", (
            f"Expected 'rows' from collection override, got {passed_zstack!r}"
        )


def test_collection_zstack_override_reaches_predict_series_bytes(
    tmp_path, mock_lif_file, mock_zstack_data,
):
    """The memory-budget prediction must use the resolved zstack mode, not
    the CLI default."""
    output_dir = tmp_path / "output"
    config_path = tmp_path / "lif-figure.yaml"
    config_path.write_text(
        "channels: [DAPI, GFP, mCherry]\n"
        "collections:\n"
        "  expA:\n"
        "    zstack: rows\n"
    )

    info = {
        "name": "expA/Sample 1",
        "channels": 3,
        "dims": MagicMock(z=5),
        "bit_depth": (16, 16, 16),
        "scale": (1.0, 1.0, 1.0, 1.0),
    }

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.predict_series_bytes") as mock_predict, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata:

        mock_list.return_value = ["expA/Sample 1"]
        mock_read.return_value = (mock_zstack_data, 0.5, 0.5)
        mock_lif = MagicMock()
        mock_lif.image_list = [info]
        mock_lif_class.return_value = mock_lif
        mock_predict.return_value = 1
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--config", str(config_path),
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0, result.output
        mock_predict.assert_called_once()
        passed_zstack = mock_predict.call_args[0][1]
        assert passed_zstack == "rows", (
            f"Expected predict_series_bytes called with 'rows', got {passed_zstack!r}"
        )


def test_series_per_slice_norm_override_reaches_normalization(
    tmp_path, mock_lif_file, mock_zstack_data,
):
    """A per-series per_slice_norm=true override must skip
    compute_normalization_ranges in the rows branch."""
    output_dir = tmp_path / "output"
    config_path = tmp_path / "lif-figure.yaml"
    config_path.write_text(
        "channels: [DAPI, GFP, mCherry]\n"
        "series:\n"
        "  Sample 1:\n"
        "    per_slice_norm: true\n"
    )

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata, \
         patch("lif_figure.cli.compute_normalization_ranges") as mock_compute_norm:

        mock_list.return_value = ["Sample 1"]
        mock_read.return_value = (mock_zstack_data, 0.5, 0.5)
        mock_lif_class.return_value = MagicMock()
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        # CLI provides --zstack rows to enter the rows branch where
        # per_slice_norm controls compute_normalization_ranges. Without
        # --zstack the branch is unreached and the test passes vacuously.
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--zstack", "rows",
            "--config", str(config_path),
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0, result.output
        mock_compute_norm.assert_not_called()


def test_series_show_metadata_override_skips_extraction(
    tmp_path, mock_lif_file, mock_lif_data,
):
    """A per-series show_metadata=false override must skip metadata extraction
    even when the CLI default would show metadata."""
    output_dir = tmp_path / "output"
    config_path = tmp_path / "lif-figure.yaml"
    config_path.write_text(
        "channels: [DAPI, GFP, mCherry]\n"
        "series:\n"
        "  Sample 1:\n"
        "    show_metadata: false\n"
    )

    with patch("lif_figure.cli.list_series") as mock_list, \
         patch("lif_figure.cli.read_series") as mock_read, \
         patch("lif_figure.cli.LifFile") as mock_lif_class, \
         patch("lif_figure.cli.extract_series_metadata") as mock_metadata:

        mock_list.return_value = ["Sample 1"]
        mock_read.return_value = (mock_lif_data, 0.5, 0.5)
        mock_lif_class.return_value = MagicMock()
        mock_metadata.return_value = MagicMock(lasers={}, detectors=[])

        runner = CliRunner()
        result = runner.invoke(main, [
            str(mock_lif_file),
            "--config", str(config_path),
            "--output", str(output_dir),
        ])

        assert result.exit_code == 0, result.output
        mock_metadata.assert_not_called()
