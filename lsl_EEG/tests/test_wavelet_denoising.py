from __future__ import annotations

import unittest

import numpy as np
import pywt

from processing.wavelet_denoising import StreamingDB2Denoiser, db2_band_denoise


def amplitude_at(signal: np.ndarray, sample_rate: float, frequency: float) -> float:
    spectrum = np.fft.rfft(signal)
    frequencies = np.fft.rfftfreq(signal.size, 1.0 / sample_rate)
    return float(np.abs(spectrum[np.argmin(np.abs(frequencies - frequency))]))


class DB2WaveletDenoisingTests(unittest.TestCase):
    def test_matches_full_a11_through_d5_reconstruction(self) -> None:
        sample_rate = 500.0
        data = np.random.default_rng(42).normal(size=(2, 8193)) + 10
        coefficients = pywt.wavedec(data, "db2", mode="symmetric", level=11)
        for detail in coefficients[-4:]:
            detail.fill(0)
        expected = pywt.waverec(coefficients, "db2", mode="symmetric")
        np.testing.assert_allclose(
            db2_band_denoise(data, sample_rate),
            expected[:, :data.shape[1]],
            atol=1e-12,
        )

    def test_attenuates_high_frequencies_and_preserves_shape(self) -> None:
        sample_rate = 500.0
        time = np.arange(0, 2, 1 / sample_rate)
        channels = np.vstack([
            np.sin(2 * np.pi * 10 * time) + np.sin(2 * np.pi * 80 * time),
            np.sin(2 * np.pi * 8 * time) + np.sin(2 * np.pi * 0.5 * time),
        ])

        denoised = db2_band_denoise(channels, sample_rate)

        self.assertEqual(denoised.shape, channels.shape)
        self.assertTrue(np.isfinite(denoised).all())
        self.assertGreater(amplitude_at(denoised[0], sample_rate, 10), amplitude_at(denoised[0], sample_rate, 80) * 5)
        self.assertGreater(amplitude_at(denoised[1], sample_rate, 0.5), 450)

    def test_streaming_chunks_keep_input_shape(self) -> None:
        denoiser = StreamingDB2Denoiser(500, 2)
        first = denoiser.process(np.ones((2, 50)))
        second = denoiser.process(np.ones((2, 200)))

        self.assertEqual(first.shape, (2, 50))
        self.assertEqual(second.shape, (2, 200))

    def test_short_startup_chunk_passes_through(self) -> None:
        data = np.arange(20, dtype=float).reshape(2, 10)
        np.testing.assert_array_equal(db2_band_denoise(data, 500), data)

    def test_low_sample_rate_does_not_break_realtime_processing(self) -> None:
        data = np.ones((1, 128))
        denoised = db2_band_denoise(data, 32)
        self.assertEqual(denoised.shape, data.shape)
        self.assertTrue(np.isfinite(denoised).all())


if __name__ == "__main__":
    unittest.main()
