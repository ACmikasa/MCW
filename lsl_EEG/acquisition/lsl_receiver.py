#!/usr/bin/env python3
"""LSL acquisition isolated from HTTP and model code."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Optional

import numpy as np
from pylsl import StreamInlet, resolve_streams

from processing.wavelet_denoising import StreamingDB2Denoiser, db2_nominal_band_hz

DEFAULT_CHANNEL_LABELS = [
    "Fp1", "Fp2", "F4", "Fz", "F3", "T7", "C3", "Cz",
    "C4", "T8", "P4", "Pz", "P3", "O1", "Oz", "O2",
]
MAX_CHANNELS = 16
MAX_SAMPLES_PER_PULL = 250
PULL_TIMEOUT_SECONDS = 0.05
BACKEND_WINDOW_SECONDS = 2.0
CLIENT_BACKLOG_SECONDS = 0.25
LSL_RESOLVE_TIMEOUT_SECONDS = 0.25
DISCOVERY_INTERVAL_SECONDS = 0.25


class LSLReceiver:
    """Discover one LSL EEG stream and keep its chunks in a bounded buffer."""

    def __init__(
        self,
        stream_name: Optional[str] = None,
        stream_type: str = "EEG",
        wavelet_denoising: bool = False,
    ):
        self.stream_name = stream_name
        self.stream_type = stream_type
        self.inlet: Optional[StreamInlet] = None
        self.connected = False
        self.streaming = False
        self.error = ""
        self.name = ""
        self.source_id = ""
        self.sample_rate = 500.0
        self.channel_count = MAX_CHANNELS
        self.channel_labels = DEFAULT_CHANNEL_LABELS.copy()
        self.total_samples = 0
        self.dropped_samples = 0
        self.started_at = time.time()
        self.wavelet_denoising = bool(wavelet_denoising)
        self._wavelet_denoiser: Optional[StreamingDB2Denoiser] = None

        # Each item is (sequence, channel-major data, timestamps, first sample index).
        self._chunks = deque()
        self._buffered_samples = 0
        self._sequence = 0
        self._lock = threading.Lock()
        self._denoiser_lock = threading.Lock()
        self._lifecycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Start discovery only after an explicit Connect command."""
        with self._lifecycle_lock:
            if self._thread and self._thread.is_alive() and not self._stop_event.is_set():
                return

            # Give each worker its own event so an old worker cannot resume
            # accidentally when a new connection attempt starts.
            stop_event = threading.Event()
            self._stop_event = stop_event
            self.streaming = False
            self.error = ""
            self._thread = threading.Thread(
                target=self._run,
                args=(stop_event,),
                name="lsl-eeg-receiver",
                daemon=True,
            )
            self._thread.start()

    def stop_streaming(self) -> None:
        self.streaming = False

    def resume_streaming(self) -> None:
        inlet = self.inlet
        if not self.connected or inlet is None:
            return
        # Drop samples accumulated while paused; resume from live data.
        try:
            inlet.flush()
        except Exception:
            pass
        with self._lock:
            self._chunks.clear()
            self._buffered_samples = 0
            self.streaming = True
            self.started_at = time.time()
        with self._denoiser_lock:
            if self._wavelet_denoiser is not None:
                self._wavelet_denoiser.reset()

    def set_wavelet_denoising(self, enabled: bool) -> bool:
        """Switch realtime db2 processing and reset its rolling history safely."""
        enabled = bool(enabled)
        with self._denoiser_lock:
            with self._lock:
                self.wavelet_denoising = enabled
                sample_rate = self.sample_rate
                channel_count = self.channel_count
            self._wavelet_denoiser = (
                StreamingDB2Denoiser(sample_rate, channel_count) if enabled else None
            )
        return enabled

    def disconnect(self) -> None:
        with self._lifecycle_lock:
            stop_event = self._stop_event
            worker = self._thread
            stop_event.set()

        with self._lock:
            self.streaming = False
            inlet = self.inlet
            self.inlet = None
            self.connected = False
            self.name = ""
            self.source_id = ""
            self.error = ""
            self._chunks.clear()
            self._buffered_samples = 0
        with self._denoiser_lock:
            self._wavelet_denoiser = None

        if inlet is not None:
            try:
                inlet.close_stream()
            except Exception:
                pass

        if worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=1.0)

        with self._lifecycle_lock:
            if self._thread is worker and worker and not worker.is_alive():
                self._thread = None

    def status(self) -> dict:
        with self._lock:
            return {
                "connected": self.connected,
                "streaming": self.connected and self.streaming,
                "name": self.name,
                "source_id": self.source_id,
                "sampling_rate": self.sample_rate,
                "num_channels": self.channel_count,
                "channel_labels": self.channel_labels,
                "total_samples": self.total_samples,
                "dropped_samples": self.dropped_samples,
                "buffered_samples": self._buffered_samples,
                "sequence": self._sequence,
                "wavelet_denoising": self.wavelet_denoising,
                "wavelet": "db2" if self.wavelet_denoising else "off",
                "wavelet_band_hz": (
                    db2_nominal_band_hz(self.sample_rate)
                    if self.wavelet_denoising
                    else None
                ),
                "error": self.error,
            }

    def chunks_after(self, sequence: int):
        with self._lock:
            unread = [item for item in self._chunks if item[0] > sequence]
            if not unread:
                return []

            # If a browser falls behind, prioritize the newest quarter-second
            # instead of replaying stale EEG and increasing visible latency.
            sample_budget = max(1, int(self.sample_rate * CLIENT_BACKLOG_SECONDS))
            selected = []
            selected_samples = 0
            for item in reversed(unread):
                selected.append(item)
                selected_samples += item[1].shape[1]
                if selected_samples >= sample_budget:
                    break
            return list(reversed(selected))

    @staticmethod
    def combine_chunks(chunks):
        """Combine selected chunks into one browser display frame."""
        if not chunks:
            raise ValueError("chunks must not be empty")
        sequence = chunks[-1][0]
        first_index = chunks[0][3]
        if len(chunks) == 1:
            return sequence, chunks[0][1], chunks[0][2], first_index
        eeg = np.concatenate([item[1] for item in chunks], axis=1)
        timestamps = np.concatenate([item[2] for item in chunks])
        return sequence, eeg, timestamps, first_index

    def _select_stream(self):
        streams = resolve_streams(wait_time=LSL_RESOLVE_TIMEOUT_SECONDS)
        if not streams:
            return None

        if self.stream_name:
            for stream in streams:
                if stream.name() == self.stream_name:
                    return stream

        for stream in streams:
            if stream.type().lower() == self.stream_type.lower():
                return stream

        # Keep the behavior of the supplied receiver: use the first stream as fallback.
        return streams[0]

    @staticmethod
    def _read_channel_labels(info, channel_count: int) -> list[str]:
        labels: list[str] = []
        try:
            channel = info.desc().child("channels").child("channel")
            for index in range(channel_count):
                label = channel.child_value("label")
                labels.append(label or f"通道{index + 1}")
                channel = channel.next_sibling()
        except Exception:
            labels = []

        if not labels or all(label.startswith("通道") for label in labels):
            labels = DEFAULT_CHANNEL_LABELS[:channel_count]
            labels.extend(f"通道{i + 1}" for i in range(len(labels), channel_count))
        return labels

    def _connect(self, stop_event: threading.Event) -> bool:
        info = self._select_stream()
        if info is None:
            self.error = "未发现 LSL 数据流，正在继续搜索"
            return False

        if stop_event.is_set():
            return False

        inlet = StreamInlet(info, max_buflen=60, recover=True)
        if stop_event.is_set():
            inlet.close_stream()
            return False
        channel_count = min(int(info.channel_count()), MAX_CHANNELS)
        nominal_rate = float(info.nominal_srate())

        with self._denoiser_lock:
            with self._lock:
                self.inlet = inlet
                self.name = info.name()
                self.source_id = info.source_id()
                self.sample_rate = nominal_rate if nominal_rate > 0 else 500.0
                self.channel_count = channel_count
                self.channel_labels = self._read_channel_labels(info, channel_count)
                self.connected = True
                self.error = ""
                self.total_samples = 0
                self.dropped_samples = 0
                self.started_at = time.time()
                self._chunks.clear()
                self._buffered_samples = 0
                self._sequence = 0
                wavelet_denoising = self.wavelet_denoising
            self._wavelet_denoiser = (
                StreamingDB2Denoiser(self.sample_rate, self.channel_count)
                if wavelet_denoising
                else None
            )

        print(
            f"[LSL] 已连接：{self.name} | {self.channel_count} 通道 | "
            f"{self.sample_rate:g} Hz | source_id={self.source_id or '-'}"
        )
        return True

    def _run(self, stop_event: threading.Event) -> None:
        while not stop_event.is_set():
            if self.inlet is None:
                try:
                    if not self._connect(stop_event):
                        stop_event.wait(DISCOVERY_INTERVAL_SECONDS)
                        continue
                except Exception as exc:
                    if stop_event.is_set():
                        break
                    with self._lock:
                        self.connected = False
                        self.error = f"LSL 连接失败：{exc}"
                    stop_event.wait(DISCOVERY_INTERVAL_SECONDS)
                    continue

            if not self.streaming:
                stop_event.wait(0.05)
                continue

            try:
                raw_samples, timestamps = self.inlet.pull_chunk(
                    timeout=PULL_TIMEOUT_SECONDS,
                    max_samples=MAX_SAMPLES_PER_PULL,
                )
                if stop_event.is_set():
                    break
                if not raw_samples:
                    continue

                # LSL gives (n_samples, n_channels); the web client expects
                # (n_channels, n_samples), matching the user's collect_data().
                sample_major = np.asarray(raw_samples, dtype=np.float64)
                if sample_major.ndim != 2:
                    continue
                sample_major = sample_major[:, : self.channel_count]
                channel_major = sample_major.T
                with self._denoiser_lock:
                    if self._wavelet_denoiser is not None:
                        channel_major = self._wavelet_denoiser.process(channel_major)
                timestamps_array = np.asarray(timestamps, dtype=np.float64)

                if timestamps_array.size != sample_major.shape[0]:
                    timestamps_array = np.arange(sample_major.shape[0], dtype=np.float64)
                    timestamps_array = timestamps_array / self.sample_rate + time.time()

                with self._lock:
                    first_index = self.total_samples
                    self.total_samples += sample_major.shape[0]
                    self._sequence += 1
                    self._chunks.append(
                        (self._sequence, channel_major, timestamps_array, first_index)
                    )
                    self._buffered_samples += sample_major.shape[0]

                    # Sliding window: retain only the latest few seconds. This
                    # buffer exists for display fan-out, not long-term storage.
                    window_samples = max(1, int(self.sample_rate * BACKEND_WINDOW_SECONDS))
                    while self._chunks and self._buffered_samples > window_samples:
                        oldest = self._chunks.popleft()
                        self._buffered_samples -= oldest[1].shape[1]
            except Exception as exc:
                if stop_event.is_set():
                    break
                with self._lock:
                    self.connected = False
                    self.error = f"LSL 接收失败：{exc}"
                    self.inlet = None
                stop_event.wait(DISCOVERY_INTERVAL_SECONDS)


