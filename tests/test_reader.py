"""Tests for LIF reader module."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from lif_figure import reader
from lif_figure.reader import (
    apply_max_projection,
    parse_zstack_mode,
    predict_series_bytes,
    read_series,
)


def _make_mock_lif(stack: np.ndarray, series_name: str = "Series001"):
    """Build a mocked LifFile whose get_image returns frames from `stack`.

    `stack` has shape (Z, C, H, W).
    """
    n_z, n_c, h, w = stack.shape

    dims = MagicMock()
    dims.z = n_z

    info = {
        "name": series_name,
        "channels": n_c,
        "dims": dims,
        "scale": (2.0, 2.0, 2.0),  # arbitrary; yields 0.5 um/pixel
    }

    image = MagicMock()

    def get_frame(z=0, t=0, c=0):
        # Returned object is wrapped in np.array() by the reader.
        return stack[z, c]

    image.get_frame.side_effect = get_frame

    lif = MagicMock()
    lif.image_list = [info]
    lif.get_image.return_value = image

    return lif


def test_parse_zstack_mode_max():
    """parse_zstack_mode should parse 'max' mode."""
    mode, z_range = parse_zstack_mode("max")

    assert mode == "max"
    assert z_range is None


def test_parse_zstack_mode_max_with_range():
    """parse_zstack_mode should parse 'max:5-15' format."""
    mode, z_range = parse_zstack_mode("max:5-15")

    assert mode == "max"
    assert z_range == (5, 15)


def test_parse_zstack_mode_frames():
    """parse_zstack_mode should parse 'frames' mode."""
    mode, z_range = parse_zstack_mode("frames")

    assert mode == "frames"
    assert z_range is None


def test_parse_zstack_mode_rows():
    """parse_zstack_mode should parse 'rows' mode."""
    mode, z_range = parse_zstack_mode("rows")

    assert mode == "rows"
    assert z_range is None


def test_apply_max_projection():
    """apply_max_projection should compute max along Z axis."""
    # Shape: (Z, C, H, W) = (3, 2, 4, 4)
    data = np.array([
        [[[1, 2], [3, 4]], [[5, 6], [7, 8]]],      # z=0
        [[[2, 3], [4, 5]], [[6, 7], [8, 9]]],      # z=1
        [[[0, 1], [2, 3]], [[4, 5], [6, 7]]],      # z=2
    ])

    result = apply_max_projection(data, z_range=None)

    # Should be max across z, shape (C, H, W)
    assert result.shape == (2, 2, 2)
    np.testing.assert_array_equal(result[0], [[2, 3], [4, 5]])


def test_apply_max_projection_with_range():
    """apply_max_projection should respect z_range."""
    data = np.array([
        [[[0, 0], [0, 0]]],  # z=0
        [[[5, 5], [5, 5]]],  # z=1
        [[[3, 3], [3, 3]]],  # z=2
        [[[1, 1], [1, 1]]],  # z=3
    ])

    result = apply_max_projection(data, z_range=(1, 2))

    # Max of z=1 and z=2 only
    assert result.shape == (1, 2, 2)
    np.testing.assert_array_equal(result[0], [[5, 5], [5, 5]])


def test_read_series_max_streaming_parity():
    """read_series in 'max' mode equals np.max over the full stack."""
    rng = np.random.default_rng(seed=42)
    stack = rng.integers(0, 1000, size=(8, 3, 16, 16), dtype=np.uint16)

    lif = _make_mock_lif(stack, "Series001")

    with patch.object(reader, "LifFile", return_value=lif):
        data, pixel_size, z_pixel_size = read_series(
            Path("dummy.lif"), "Series001", "max"
        )

    expected = np.max(stack, axis=0)
    np.testing.assert_array_equal(data, expected)
    assert data.shape == (3, 16, 16)
    assert pixel_size == 0.5
    assert z_pixel_size == 0.5


def test_read_series_max_streaming_with_z_range():
    """read_series 'max:start-end' should match np.max over that subrange."""
    rng = np.random.default_rng(seed=7)
    stack = rng.integers(0, 1000, size=(20, 2, 8, 8), dtype=np.uint16)

    lif = _make_mock_lif(stack, "Series001")

    with patch.object(reader, "LifFile", return_value=lif):
        data, _, _ = read_series(Path("dummy.lif"), "Series001", "max:5-15")

    expected = np.max(stack[5:16], axis=0)
    np.testing.assert_array_equal(data, expected)


def test_read_series_max_uses_streaming_not_apply_max_projection():
    """Spy: max-mode read_series must take the streaming path.

    Streaming uses np.maximum(..., out=acc) to fold one slice at a time
    instead of building a (Z, C, H, W) array and calling apply_max_projection.
    """
    stack = np.arange(4 * 2 * 4 * 4, dtype=np.uint16).reshape(4, 2, 4, 4)

    lif = _make_mock_lif(stack, "Series001")

    with patch.object(reader, "LifFile", return_value=lif), \
         patch.object(reader, "apply_max_projection") as spy_apply:
        read_series(Path("dummy.lif"), "Series001", "max")

    # The streaming path must NOT call apply_max_projection.
    spy_apply.assert_not_called()


def test_read_series_max_calls_np_maximum_with_out():
    """Spy: streaming uses np.maximum(out=acc) for in-place folding."""
    stack = np.arange(5 * 2 * 4 * 4, dtype=np.uint16).reshape(5, 2, 4, 4)

    lif = _make_mock_lif(stack, "Series001")

    real_maximum = np.maximum
    out_call_count = 0

    def spy_maximum(*args, **kwargs):
        nonlocal out_call_count
        if "out" in kwargs and kwargs["out"] is not None:
            out_call_count += 1
        return real_maximum(*args, **kwargs)

    with patch.object(reader, "LifFile", return_value=lif), \
         patch.object(reader.np, "maximum", side_effect=spy_maximum):
        read_series(Path("dummy.lif"), "Series001", "max")

    # With Z=5, streaming initializes with z=0 then folds 4 more slices.
    assert out_call_count == 4


def test_read_series_frames_mode_unchanged():
    """frames mode should still return (Z, C, H, W) via the original path."""
    stack = np.arange(3 * 2 * 4 * 4, dtype=np.uint16).reshape(3, 2, 4, 4)

    lif = _make_mock_lif(stack, "Series001")

    with patch.object(reader, "LifFile", return_value=lif):
        data, _, _ = read_series(Path("dummy.lif"), "Series001", "frames")

    assert data.shape == (3, 2, 4, 4)
    np.testing.assert_array_equal(data, stack)


def _dims(*, z, x, y):
    return SimpleNamespace(z=z, x=x, y=y)


def test_predict_bytes_max_mode_uses_two_slices():
    info = {
        "channels": 4,
        "dims": _dims(z=50, x=2048, y=2048),
        "bit_depth": [16],
    }
    # max mode after streaming: 2 x C x H x W x 2 bytes
    assert predict_series_bytes(info, "max") == 2 * 4 * 2048 * 2048 * 2


def test_predict_bytes_rows_mode_uses_full_stack():
    info = {
        "channels": 4,
        "dims": _dims(z=50, x=2048, y=2048),
        "bit_depth": [16],
    }
    assert predict_series_bytes(info, "rows") == 50 * 4 * 2048 * 2048 * 2


def test_predict_bytes_frames_mode_uses_full_stack():
    info = {
        "channels": 4,
        "dims": _dims(z=50, x=2048, y=2048),
        "bit_depth": [16],
    }
    assert predict_series_bytes(info, "frames") == 50 * 4 * 2048 * 2048 * 2


def test_predict_bytes_defaults_to_16_bit_when_missing():
    info = {"channels": 2, "dims": _dims(z=10, x=512, y=512)}
    assert predict_series_bytes(info, "rows") == 10 * 2 * 512 * 512 * 2


def test_predict_bytes_treats_missing_z_as_one():
    info = {
        "channels": 1,
        "dims": _dims(z=None, x=512, y=512),
        "bit_depth": [16],
    }
    assert predict_series_bytes(info, "max") == 2 * 1 * 512 * 512 * 2


def test_predict_bytes_8_bit_halves_size():
    info = {
        "channels": 2,
        "dims": _dims(z=10, x=512, y=512),
        "bit_depth": [8],
    }
    assert predict_series_bytes(info, "rows") == 10 * 2 * 512 * 512 * 1


def test_predict_bytes_max_with_single_z_returns_two_slices():
    """Even with no Z-stack, max mode reports 2-slice peak (the streaming
    init still allocates the accumulator)."""
    info = {
        "channels": 2,
        "dims": _dims(z=1, x=512, y=512),
        "bit_depth": [16],
    }
    assert predict_series_bytes(info, "max") == 2 * 2 * 512 * 512 * 2


def test_predict_bytes_max_with_range_treated_as_max():
    """max:5-15 syntax predicts the same as plain max; Z-range affects
    output, not peak."""
    info = {
        "channels": 2,
        "dims": _dims(z=20, x=512, y=512),
        "bit_depth": [16],
    }
    assert predict_series_bytes(info, "max:5-15") == predict_series_bytes(info, "max")


def test_predict_bytes_rejects_unknown_mode():
    import pytest
    info = {
        "channels": 1,
        "dims": _dims(z=1, x=8, y=8),
        "bit_depth": [16],
    }
    with pytest.raises(ValueError, match="Unknown zstack mode"):
        predict_series_bytes(info, "MAX")
