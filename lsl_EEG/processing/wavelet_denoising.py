"""Realtime db2 reconstruction of A11 plus D11 through D5."""

from __future__ import annotations

import numpy as np
import pywt


DB2_WAVELET = pywt.Wavelet("db2")
APPROXIMATION_LEVEL = 4
DECIMATION = 2**APPROXIMATION_LEVEL
MIN_WINDOW_SAMPLES = (DB2_WAVELET.dec_len - 1) * DECIMATION
DB2_CENTER_FREQUENCY = float(pywt.central_frequency(DB2_WAVELET))


def db2_nominal_band_hz(sample_rate: float) -> list[float]:
    """Return the range by the reference MATLAB scale-to-frequency convention."""
    return [0.0, DB2_CENTER_FREQUENCY * sample_rate / DECIMATION]


def db2_band_denoise(samples: np.ndarray, sample_rate: float) -> np.ndarray:
    """Keep A4, which reconstructs the same signal as A11 + D11 + ... + D5.

    Computing only four levels makes the reconstruction possible on short
    realtime windows. Input and output are both channel-major.
    """
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim != 2:
        raise ValueError("samples must have shape (channels, samples)")
    if not np.isfinite(sample_rate) or sample_rate <= 0:
        raise ValueError("sample_rate must be positive and finite")
    if data.shape[1] < MIN_WINDOW_SAMPLES:
        return data.copy()

    coefficients = pywt.wavedec(
        data, DB2_WAVELET, mode="symmetric", level=APPROXIMATION_LEVEL, axis=-1
    )
    for detail in coefficients[1:]:
        detail.fill(0)
    reconstructed = pywt.waverec(coefficients, DB2_WAVELET, mode="symmetric", axis=-1)
    return reconstructed[:, : data.shape[1]]


class StreamingDB2Denoiser:
    """Apply db2 reconstruction to incoming chunks using a rolling history."""

    def __init__(
        self,
        sample_rate: float,
        channel_count: int,
        history_seconds: float = 2.0,
    ) -> None:
        self.sample_rate = float(sample_rate)
        self.channel_count = int(channel_count)
        self.history_samples = max(MIN_WINDOW_SAMPLES, int(self.sample_rate * history_seconds))
        self.reset()

    def reset(self) -> None:
        self._history = np.empty((self.channel_count, 0), dtype=np.float64)

    def process(self, samples: np.ndarray) -> np.ndarray:
        data = np.asarray(samples, dtype=np.float64)
        if data.ndim != 2 or data.shape[0] != self.channel_count:
            raise ValueError(
                f"samples must have shape ({self.channel_count}, samples), got {data.shape}"
            )
        if data.shape[1] == 0:
            return data.copy()

        combined = np.concatenate((self._history, data), axis=1)
        denoised = db2_band_denoise(combined, self.sample_rate)
        # Trim in whole decimation blocks so the wavelet grid does not shift
        # when LSL delivers a different number of samples in the next chunk.
        excess = max(0, combined.shape[1] - self.history_samples)
        trim = excess // DECIMATION * DECIMATION
        self._history = combined[:, trim:].copy()
        return denoised[:, -data.shape[1] :]
