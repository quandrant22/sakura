"""scripts/benchmark_gigaam_v4.py — профилирование локального слуха GigaAM-v4 (CPU, 0% GPU).

Замеряет время каждого этапа (audio_prep_ms, vad_ms, stt_infer_ms, cpu_pct, ram_mb)
и сравнивает режимы vad_full и streaming (320 / 640 ms).
"""
from __future__ import annotations

import argparse
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from desktop.core.audio_dsp import AudioPreprocessor, TARGET_RATE
from desktop.core.stt_onnx import StreamingChunkBuffer, process_resource_snapshot, set_current_thread_below_normal


def _make_test_speech_like(duration_s: float = 2.0) -> np.ndarray:
    t = np.linspace(0.0, duration_s, int(TARGET_RATE * duration_s), endpoint=False, dtype=np.float32)
    sig = 0.12 * np.sin(2.0 * np.pi * 220.0 * t) + 0.06 * np.sin(2.0 * np.pi * 440.0 * t)
    noise = np.random.default_rng(42).normal(0.0, 0.008, size=t.shape).astype(np.float32)
    return (sig + noise).astype(np.float32)


def run_benchmark(load_model: bool = False) -> dict:
    set_current_thread_below_normal()
    audio = _make_test_speech_like(2.0)
    dsp = AudioPreprocessor()

    # 1. Профилирование DSP
    prep_runs = []
    for _ in range(5):
        cleaned = dsp.process_utterance(audio)
        prep_runs.append(dsp.last_prep_ms)
    avg_prep = sum(prep_runs) / len(prep_runs)

    # 2. Профилирование Silero VAD (если установлен)
    vad_ms = 0.0
    try:
        from desktop.core.hearing import SileroVAD
        vad = SileroVAD()
        pcm = (np.clip(cleaned, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
        frame_bytes = 512 * 2
        t0 = time.perf_counter()
        frames = 0
        for i in range(0, len(pcm) - frame_bytes + 1, frame_bytes):
            vad.speech_prob(pcm[i:i + frame_bytes])
            frames += 1
        vad_ms = (time.perf_counter() - t0) * 1000.0
        vad_per_frame = vad_ms / max(1, frames)
    except Exception:
        vad_per_frame = 0.0

    # 3. Профилирование streaming буфера 320 / 640 ms
    stream_stats = {}
    pcm16 = (np.clip(cleaned, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    for chunk_ms in (320, 640):
        buf = StreamingChunkBuffer(chunk_ms=chunk_ms)
        t0 = time.perf_counter()
        chunks = 0
        for i in range(0, len(pcm16), 1024):
            if buf.push_pcm16(pcm16[i:i + 1024]) is not None:
                chunks += 1
        stream_stats[f"stream_{chunk_ms}ms_chunks"] = chunks
        stream_stats[f"stream_{chunk_ms}ms_overhead_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)

    stt_infer_ms = None
    stt_backend = None
    stt_model = None
    stt_device = "cpu"
    if load_model:
        import psutil
        from desktop.core.hearing import SpeechRecognizer
        proc = psutil.Process(os.getpid())
        rec = SpeechRecognizer()
        # Прогрев (первый прогон прогревает JIT/кэши)
        _ = rec.transcribe(cleaned)
        proc.cpu_percent(interval=None)
        audio_25s = dsp.process_utterance(_make_test_speech_like(2.5))
        t0 = time.perf_counter()
        _ = rec.transcribe(audio_25s)
        stt_infer_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        cpu_during = round(float(proc.cpu_percent(interval=None)), 1)
        stt_backend = rec.backend
        stt_model = getattr(rec, "_gigaam_name", "") or rec.diagnostics().get("active")
        inner = getattr(getattr(rec, "_gigaam", None), "model", getattr(rec, "_gigaam", None))
        if inner is not None and hasattr(inner, "parameters"):
            try:
                stt_device = str(next(inner.parameters()).device)
            except Exception:
                stt_device = "cpu"
    else:
        cpu_during = None

    cpu_pct, ram_mb = process_resource_snapshot()
    report = {
        "audio_prep_ms": round(avg_prep, 2),
        "vad_total_ms": round(vad_ms, 2),
        "vad_per_frame_ms": round(vad_per_frame, 3),
        "stt_infer_ms": stt_infer_ms,
        "stt_backend": stt_backend,
        "stt_model": stt_model,
        "stt_device": stt_device,
        "cpu_pct": cpu_during if cpu_during is not None else cpu_pct,
        "ram_mb": ram_mb,
        "gpu_used": False,
        **stream_stats,
    }
    print("[benchmark_gigaam_v4]", report)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--with-model", action="store_true", help="Загрузить реальную модель GigaAM-v4 и замерить инференс")
    args = ap.parse_args()
    run_benchmark(load_model=args.with_model)
