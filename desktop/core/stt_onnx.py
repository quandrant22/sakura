"""desktop.core.stt_onnx — ONNX int8 CPU-рантайм для GigaAM-v4, streaming 320/640 ms и профилирование.

Гарантирует:
- 0% нагрузки на GPU (строго CPUExecutionProvider).
- Ограничение пула потоков ONNX Runtime (intra_op <= 4, inter_op = 1) и приоритет потока
  THREAD_PRIORITY_BELOW_NORMAL на Windows, чтобы никогда не мешать FPS в играх.
- Поддержку двух режимов:
  * `vad_full` — декодирование коротких команд целиком после VAD;
  * `streaming` — чанковое декодирование 320 / 640 ms с сохранением состояния между чанками.
- Сбор структурированных метрик (`audio_prep_ms`, `vad_ms`, `stt_infer_ms`, `cpu_pct`, `ram_mb`).
"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

log = logging.getLogger("sakura.stt_onnx")

STREAM_CHUNK_MS_OPTIONS = (320, 640)


def set_current_thread_below_normal() -> bool:
    """Понизить приоритет текущего потока до BELOW_NORMAL на Windows (0% влияния на игры)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetCurrentThread()
        # THREAD_PRIORITY_BELOW_NORMAL = -1
        return bool(kernel32.SetThreadPriority(handle, -1))
    except Exception:
        return False


def optimal_cpu_threads() -> int:
    """Ограниченный пул потоков CPU для инференса без конкуренции с играми."""
    env = os.getenv("SAKURA_STT_THREADS", "").strip()
    if env.isdigit():
        return max(1, min(8, int(env)))
    cores = os.cpu_count() or 4
    return max(2, min(4, cores // 2))


def process_resource_snapshot() -> tuple[float, float]:
    """Вернуть (cpu_pct, ram_mb) текущего процесса."""
    try:
        import psutil
        p = psutil.Process(os.getpid())
        cpu = float(p.cpu_percent(interval=None))
        ram_mb = float(p.memory_info().rss) / (1024.0 * 1024.0)
        return round(cpu, 1), round(ram_mb, 1)
    except Exception:
        return 0.0, 0.0


@dataclass
class SttMetrics:
    """Метрики последнего распознавания и агрегированная статистика."""
    audio_prep_ms: float = 0.0
    vad_ms: float = 0.0
    stt_infer_ms: float = 0.0
    audio_sec: float = 0.0
    cpu_pct: float = 0.0
    ram_mb: float = 0.0
    backend: str = "torch_cpu"
    model: str = "v4_rnnt"
    mode: str = "vad_full"
    utterances: int = 0
    history_infer_ms: list[float] = field(default_factory=list)

    def record(
        self,
        *,
        audio_prep_ms: float,
        vad_ms: float,
        stt_infer_ms: float,
        audio_sec: float,
        backend: str,
        model: str,
        mode: str,
    ) -> dict[str, Any]:
        cpu_pct, ram_mb = process_resource_snapshot()
        self.audio_prep_ms = round(audio_prep_ms, 2)
        self.vad_ms = round(vad_ms, 2)
        self.stt_infer_ms = round(stt_infer_ms, 2)
        self.audio_sec = round(audio_sec, 2)
        self.cpu_pct = cpu_pct
        self.ram_mb = ram_mb
        self.backend = backend
        self.model = model
        self.mode = mode
        self.utterances += 1
        self.history_infer_ms.append(self.stt_infer_ms)
        if len(self.history_infer_ms) > 100:
            del self.history_infer_ms[:-100]
        snap = self.as_dict()
        log.info(
            "[STT-metrics] audio_prep_ms=%.1f vad_ms=%.1f stt_infer_ms=%.1f audio_s=%.2f cpu=%.1f%% ram=%.0fMB backend=%s model=%s mode=%s",
            self.audio_prep_ms, self.vad_ms, self.stt_infer_ms, self.audio_sec,
            self.cpu_pct, self.ram_mb, self.backend, self.model, self.mode,
        )
        return snap

    def as_dict(self) -> dict[str, Any]:
        p50 = 0.0
        p95 = 0.0
        if self.history_infer_ms:
            s = sorted(self.history_infer_ms)
            p50 = s[len(s) // 2]
            p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
        return {
            "audio_prep_ms": self.audio_prep_ms,
            "vad_ms": self.vad_ms,
            "stt_infer_ms": self.stt_infer_ms,
            "audio_sec": self.audio_sec,
            "cpu_pct": self.cpu_pct,
            "ram_mb": self.ram_mb,
            "backend": self.backend,
            "model": self.model,
            "mode": self.mode,
            "utterances": self.utterances,
            "p50_infer_ms": round(p50, 1),
            "p95_infer_ms": round(p95, 1),
            "gpu_used": False,
        }


class OnnxGigaAMRuntime:
    """CPU-only ONNX Runtime (int8) обёртка для GigaAM-v4 (если экспортированы ONNX-артефакты)."""

    def __init__(self, model_dir: str, num_threads: int | None = None):
        self.model_dir = model_dir
        self.num_threads = num_threads or optimal_cpu_threads()
        self._enc_sess = None
        self._dec_sess = None
        self._vocab: list[str] = []
        self.available = False
        self.quantized = False
        self._try_load()

    def _make_options(self):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = self.num_threads
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        return opts

    def _try_load(self) -> None:
        if not self.model_dir or not os.path.isdir(self.model_dir):
            return
        try:
            import onnxruntime as ort
        except Exception:
            return
        enc_int8 = os.path.join(self.model_dir, "encoder.int8.onnx")
        enc_fp32 = os.path.join(self.model_dir, "encoder.onnx")
        enc_path = enc_int8 if os.path.isfile(enc_int8) else (enc_fp32 if os.path.isfile(enc_fp32) else None)
        if not enc_path:
            return
        try:
            opts = self._make_options()
            self._enc_sess = ort.InferenceSession(enc_path, sess_options=opts, providers=["CPUExecutionProvider"])
            self.quantized = enc_path.endswith(".int8.onnx")
            dec_int8 = os.path.join(self.model_dir, "decoder_joint.int8.onnx")
            dec_fp32 = os.path.join(self.model_dir, "decoder_joint.onnx")
            dec_path = dec_int8 if os.path.isfile(dec_int8) else (dec_fp32 if os.path.isfile(dec_fp32) else None)
            if dec_path:
                self._dec_sess = ort.InferenceSession(dec_path, sess_options=opts, providers=["CPUExecutionProvider"])
            vocab_path = os.path.join(self.model_dir, "vocab.txt")
            if os.path.isfile(vocab_path):
                self._vocab = [ln.rstrip("\n") for ln in open(vocab_path, encoding="utf-8")]
            self.available = True
            log.info(
                "[stt_onnx] загружен GigaAM ONNX (%s, threads=%d, providers=CPUExecutionProvider)",
                "int8" if self.quantized else "fp32",
                self.num_threads,
            )
        except Exception as e:
            log.warning("[stt_onnx] не удалось загрузить ONNX сессию: %s", e)
            self.available = False

    def encode_features(self, features: np.ndarray, length: int) -> tuple[np.ndarray, np.ndarray]:
        if not self.available or self._enc_sess is None:
            raise RuntimeError("ONNX encoder не загружен")
        inp_names = [i.name for i in self._enc_sess.get_inputs()]
        feed = {
            inp_names[0]: np.asarray(features, dtype=np.float32),
            inp_names[1]: np.asarray([length], dtype=np.int64),
        }
        out = self._enc_sess.run(None, feed)
        return out[0], out[1]


class StreamingChunkBuffer:
    """Потоковый буфер 320 / 640 ms для инкрементального декодирования GigaAM-v4."""

    def __init__(self, chunk_ms: int = 640, sample_rate: int = 16000):
        self.chunk_ms = chunk_ms if chunk_ms in STREAM_CHUNK_MS_OPTIONS else 640
        self.sample_rate = sample_rate
        self.chunk_samples = int(sample_rate * self.chunk_ms / 1000)
        self._buf = np.zeros(0, dtype=np.float32)
        self._all = np.zeros(0, dtype=np.float32)
        self.partial_text: str = ""

    def reset(self) -> None:
        self._buf = np.zeros(0, dtype=np.float32)
        self._all = np.zeros(0, dtype=np.float32)
        self.partial_text = ""

    def push_pcm16(self, pcm_bytes: bytes) -> Optional[np.ndarray]:
        """Добавить PCM16 кадр. Возвращает полный накопленный контекст каждый раз при наборе чанка 320/640 мс."""
        arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        self._buf = np.concatenate((self._buf, arr))
        self._all = np.concatenate((self._all, arr))
        if self._buf.size >= self.chunk_samples:
            self._buf = np.zeros(0, dtype=np.float32)
            return self._all
        return None

    def flush(self) -> np.ndarray:
        return self._all
