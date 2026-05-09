"""LIF file reading and Z-stack processing."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
from readlif.reader import LifFile


@dataclass
class DetectorInfo:
    """Information about a detector channel."""
    name: str
    mode: str  # "Std", "PC" (PhotonCounting), or "-" (PMT has no mode)
    gain: float
    detector_type: str = "HyD"  # "HyD" or "PMT" - affects gain display (% vs V)


@dataclass
class SeriesMetadata:
    """Acquisition metadata for a series."""
    lasers: dict[str, float] = field(default_factory=dict)  # wavelength -> power %
    detectors: list[DetectorInfo] = field(default_factory=list)


def extract_series_metadata(lif: LifFile, series_name: str) -> SeriesMetadata:
    """Extract acquisition metadata for a series from LIF XML.

    Args:
        lif: LifFile object
        series_name: Name of the series (may include collection path like "Collection/Series001")

    Returns:
        SeriesMetadata with laser and detector info
    """
    metadata = SeriesMetadata()
    root = lif.xml_root

    # Extract just the series name without collection path for XML matching
    # e.g., "New collection001/Series001" -> "Series001"
    xml_series_name = series_name.split('/')[-1] if '/' in series_name else series_name

    # Find the series Element
    for elem in root.iter('Element'):
        if elem.get('Name') == xml_series_name:
            # Get active channels from MultiBand elements
            active_channels = _get_active_channels(elem)

            # Find HardwareSetting attachment
            for attachment in elem.iter('Attachment'):
                if attachment.get('Name') == 'HardwareSetting':
                    _extract_lasers(attachment, metadata)
                    _extract_detectors(attachment, metadata, active_channels)
                    break
            break

    return metadata


def _get_active_channels(series_element) -> list[int]:
    """Identify active detector channels from MultiBand detection ranges.

    MultiBand elements define spectral detection windows. Inactive channels
    have narrow placeholder ranges (~5nm), while active channels have
    meaningful detection ranges (>10nm).

    Args:
        series_element: XML Element for the series

    Returns:
        Sorted list of active channel numbers
    """
    active = []
    seen: set[str] = set()

    for mb in series_element.iter('MultiBand'):
        ch = mb.get('Channel')
        if ch and ch not in seen:
            seen.add(ch)
            try:
                left = float(mb.get('LeftWorld', 0))
                right = float(mb.get('RightWorld', 0))
                width = right - left
                if width > 10:  # Active detection window threshold
                    active.append(int(ch))
            except (ValueError, TypeError):
                pass

    return sorted(active)


def _extract_lasers(attachment, metadata: SeriesMetadata) -> None:
    """Extract active laser settings from HardwareSetting."""
    # Find AOTF sections with IsChanged="1" (active during acquisition)
    for aotf in attachment.iter('Aotf'):
        if aotf.get('IsChanged') == '1':
            for laser in aotf.iter('LaserLineSetting'):
                wavelength = laser.get('LaserLine')
                intensity_str = laser.get('IntensityDev', '0')
                try:
                    intensity = float(intensity_str)
                    if intensity > 0.001 and wavelength:
                        # Store as percentage, cap display at reasonable max
                        metadata.lasers[wavelength] = intensity
                except ValueError:
                    pass


def _extract_detectors(
    attachment,
    metadata: SeriesMetadata,
    active_channels: Optional[list[int]] = None,
) -> None:
    """Extract detector settings from HardwareSetting.

    Uses active_channels (from MultiBand) to identify which detectors were
    actually used for imaging. Supports both HyD and PMT detectors.

    Args:
        attachment: HardwareSetting XML element
        metadata: SeriesMetadata to populate
        active_channels: List of active channel numbers from MultiBand.
                        If None, falls back to Gain > 0 heuristic.
    """
    # Collect detectors with complete info, keyed by channel
    detectors_by_channel: dict[int, DetectorInfo] = {}

    for detector in attachment.iter('Detector'):
        # Only consider detectors with Gain info (complete acquisition settings)
        if not detector.get('Gain'):
            continue

        name = detector.get('Name', '')
        try:
            channel = int(detector.get('Channel', '0'))
        except ValueError:
            continue

        # Skip channel 100 (PMT Trans - transmitted light)
        if channel == 100:
            continue

        # Get acquisition mode based on detector type
        if name.startswith('PMT'):
            mode = "-"  # PMT has no acquisition mode concept
        else:
            mode_name = detector.get('AcquisitionModeName', '')
            if mode_name == "PhotonCounting":
                mode = "PC"
            elif mode_name == "PhotonIntegration":
                mode = "Std"
            else:
                mode = "Std"

        # Get gain
        gain_str = detector.get('Gain', '0')
        try:
            gain = float(gain_str)
        except ValueError:
            gain = 0.0

        # Determine detector type
        detector_type = "PMT" if name.startswith('PMT') else "HyD"

        # Store by channel (later entries overwrite, but they should be the same)
        detectors_by_channel[channel] = DetectorInfo(
            name=name, mode=mode, gain=gain, detector_type=detector_type
        )

    # Determine which channels to include
    if active_channels:
        # Use MultiBand-derived active channels
        channels_to_use = [ch for ch in active_channels if ch in detectors_by_channel]
    else:
        # Fallback: use all channels with Gain > 0, sorted by channel number
        channels_to_use = sorted(
            ch for ch, det in detectors_by_channel.items() if det.gain > 0
        )

    # Add detectors in channel order
    for channel in channels_to_use:
        if channel in detectors_by_channel:
            metadata.detectors.append(detectors_by_channel[channel])


def parse_zstack_mode(mode_str: str) -> tuple[str, Optional[tuple[int, int]]]:
    """Parse Z-stack mode string.

    Args:
        mode_str: Mode string like 'max', 'max:5-15', 'frames', 'rows'

    Returns:
        Tuple of (mode, z_range) where z_range is None or (start, end)
    """
    if mode_str.startswith("max:"):
        range_part = mode_str[4:]
        start, end = range_part.split("-")
        return ("max", (int(start), int(end)))

    return (mode_str, None)


# read_series streams instead; apply_max_projection remains for any external use.
def apply_max_projection(
    data: np.ndarray,
    z_range: Optional[tuple[int, int]] = None
) -> np.ndarray:
    """Apply max projection along Z axis.

    Args:
        data: Array with shape (Z, C, H, W)
        z_range: Optional (start, end) indices for Z range

    Returns:
        Array with shape (C, H, W) after max projection
    """
    if z_range is not None:
        start, end = z_range
        data = data[start:end + 1]

    return np.max(data, axis=0)


def _streaming_max(
    image,
    n_z: int,
    n_c: int,
    z_range: Optional[tuple[int, int]] = None,
) -> np.ndarray:
    """Fold max projection over Z one slice at a time.

    Peak memory is 2 x C x H x W (accumulator plus current slice) instead of
    Z x C x H x W. np.maximum(..., out=acc) updates the accumulator in-place
    with no per-slice allocation.

    Args:
        image: readlif image object exposing get_frame(z, t, c).
        n_z: Total number of Z slices in the series.
        n_c: Number of channels.
        z_range: Optional inclusive (start, end) Z range.

    Returns:
        Array with shape (C, H, W).
    """
    if z_range is not None:
        z_indices = range(z_range[0], z_range[1] + 1)
    else:
        z_indices = range(n_z)

    acc: Optional[np.ndarray] = None
    for z in z_indices:
        slice_data = np.stack(
            [np.array(image.get_frame(z=z, t=0, c=c)) for c in range(n_c)],
            axis=0,
        )
        if acc is None:
            acc = slice_data.copy()
        else:
            np.maximum(acc, slice_data, out=acc)

    if acc is None:
        # Defensive: should only hit this if z_range is empty.
        raise ValueError("No Z slices to project")
    return acc


def list_series(path: Path) -> list[str]:
    """List all series names in a LIF file.

    Args:
        path: Path to LIF file

    Returns:
        List of series names
    """
    lif = LifFile(str(path))
    return [info.get("name", f"Series {i}") for i, info in enumerate(lif.image_list)]


def predict_series_bytes(info: dict, zstack_mode: str) -> int:
    """Predict in-RAM bytes for read_series with the given zstack mode.

    Accepts the same raw zstack string as `read_series` (including
    suffixed forms like ``"max:5-15"``); the suffix doesn't change peak
    RAM.

    Returns a lower-bound estimate of peak RAM, not a tight upper bound.

    `max` mode streams Z slices and reports `2 * slice_bytes` (the running
    accumulator plus one slice being folded in). In practice, peak RAM is
    transiently a bit higher: building each slice via
    `np.stack([get_frame(...) for c in ...])` allocates the C per-channel
    frames plus the stacked slice before `np.maximum(..., out=acc)` folds
    it in. The 2-slice value is the right working approximation; the
    `max_memory_fraction` headroom (default 0.75) absorbs the transient.

    `frames` and `rows` keep the full (Z, C, H, W) stack in memory and
    report `n_z * slice_bytes`. Defaults to 16-bit when `bit_depth` is
    absent from the info dict.
    """
    canonical, _ = parse_zstack_mode(zstack_mode)
    if canonical not in {"max", "frames", "rows"}:
        raise ValueError(f"Unknown zstack mode: {zstack_mode!r}")

    dims = info.get("dims")
    if dims is None:
        raise ValueError(f"info dict missing 'dims': {info!r}")
    n_z = getattr(dims, "z", None) or 1
    n_c = info.get("channels", 1)
    h = getattr(dims, "y", None)
    w = getattr(dims, "x", None)
    if not h or not w:
        raise ValueError(f"info['dims'] missing x/y: {dims!r}")
    bits = (info.get("bit_depth") or [16])[0]
    bytes_per_px = max(bits // 8, 1)
    slice_bytes = n_c * h * w * bytes_per_px
    return (2 if canonical == "max" else n_z) * slice_bytes


def read_series(
    path: Path,
    series_name: str,
    zstack_mode: str = "max",
) -> tuple[np.ndarray, Optional[float], Optional[float]]:
    """Read a single series from a LIF file.

    Args:
        path: Path to LIF file
        series_name: Name of series to read
        zstack_mode: Z-stack handling mode

    Returns:
        Tuple of (channels_array, pixel_size_um, z_pixel_size_um)
        channels_array has shape (C, H, W) for max projection
        or (Z, C, H, W) for frames/rows modes
    """
    lif = LifFile(str(path))
    mode, z_range = parse_zstack_mode(zstack_mode)

    # Find the series by name
    series_idx = None
    for i, info in enumerate(lif.image_list):
        if info.get("name") == series_name:
            series_idx = i
            break

    if series_idx is None:
        raise ValueError(f"Series '{series_name}' not found in {path}")

    info = lif.image_list[series_idx]
    image = lif.get_image(series_idx)

    n_channels = info.get("channels", 1)
    dims = info.get("dims")
    n_z = getattr(dims, "z", 1) if dims else 1

    # Extract pixel size (scale is in pixels/um, we need um/pixel)
    scale_info = info.get("scale", (None, None, None))
    pixel_size_um = 1.0 / scale_info[0] if scale_info and scale_info[0] else None
    z_pixel_size_um = 1.0 / scale_info[2] if scale_info and len(scale_info) > 2 and scale_info[2] else None

    # Stream max projection one slice at a time to bound peak memory at
    # 2 x C x H x W instead of Z x C x H x W.
    if mode == "max":
        data = _streaming_max(image, n_z, n_channels, z_range)
        return data, pixel_size_um, z_pixel_size_um

    # Read all frames for frames/rows modes (genuinely need every slice).
    frames = []
    for z in range(n_z):
        channel_data = []
        for c in range(n_channels):
            try:
                frame = image.get_frame(z=z, t=0, c=c)
                channel_data.append(np.array(frame))
            except Exception:
                # Fallback for simpler images
                if z == 0 and c == 0:
                    frame = image.get_frame()
                    channel_data.append(np.array(frame))
                break
        if channel_data:
            frames.append(np.stack(channel_data, axis=0))

    if not frames:
        raise ValueError(f"Could not read any frames from series '{series_name}'")

    # Stack Z frames: shape (Z, C, H, W). For 'frames' and 'rows' modes
    # we keep the full Z dimension; max mode returned earlier via streaming.
    data = np.stack(frames, axis=0) if len(frames) > 1 else frames[0][np.newaxis, ...]

    return data, pixel_size_um, z_pixel_size_um
