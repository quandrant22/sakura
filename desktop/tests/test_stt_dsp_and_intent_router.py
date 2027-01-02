"""Тесты локального слуха, аудиотракта, ONNX/метрик и контекстного Intent Router (Этап 6)."""
import numpy as np

from desktop.core.audio_dsp import (
    AudioPreprocessor,
    RingPreRollBuffer,
    TARGET_RATE,
    is_silence_audio,
    resample_to_16k_f32,
)
from desktop.core.intent_router import (
    ContextualIntentRouter,
    LastActionMemory,
    is_false_trigger_text,
)
from desktop.core.stt_onnx import StreamingChunkBuffer, SttMetrics, optimal_cpu_threads


def test_ring_preroll_buffer_preserves_last_384ms():
    buf = RingPreRollBuffer(duration_ms=384, frame_ms=32)  # 12 frames
    for i in range(20):
        buf.push(bytes([i]) * 1024)
    assert len(buf) == 12
    drained = buf.drain()
    assert len(drained) == 12 * 1024
    # Первым байтом должен быть кадр #8 (20 - 12 = 8)
    assert drained[0] == 8
    assert len(buf) == 0


def test_audio_dsp_resample_silence_gate_and_agc():
    # Тишина отсекается до вызова GigaAM-v4
    silent = np.zeros(TARGET_RATE, dtype=np.float32)
    assert is_silence_audio(silent) is True

    # Ресемплинг 48 kHz -> 16 kHz
    t48 = np.linspace(0.0, 1.0, 48000, endpoint=False, dtype=np.float32)
    sig48 = 0.03 * np.sin(2.0 * np.pi * 300.0 * t48)
    sig16 = resample_to_16k_f32(sig48, 48000)
    assert sig16.size == 16000
    assert is_silence_audio(sig16) is False

    # DSP: HPF + NS + AGC поднимает тихий сигнал без клиппинга
    dsp = AudioPreprocessor(enable_hpf=True, enable_ns=True, enable_agc=True)
    cleaned = dsp.process_utterance(sig48, src_rate=48000)
    assert cleaned.size == 16000
    assert dsp.last_prep_ms >= 0.0
    assert float(np.max(np.abs(cleaned))) <= 1.0
    assert float(np.sqrt(np.mean(cleaned * cleaned))) > float(np.sqrt(np.mean(sig16 * sig16)))


def test_contextual_intent_router_music_and_volume_ttl():
    now = [100.0]
    mem = LastActionMemory(ttl_s=25.0, clock=lambda: now[0])
    router = ContextualIntentRouter(mem)

    # Без контекста и без музыки обычная короткая фраза не перехватывается
    assert router.route("не то, давай дальше", media_playing=False) is None

    # После музыкальной команды в пределах TTL 25 с — гарантированный роут в music:next
    mem.remember_raw_command("music:play")
    r1 = router.route("не то, давай дальше")
    assert r1 is not None and r1.command == "music:next"

    r2 = router.route("верни назад")
    assert r2 is not None and r2.command == "music:prev"

    r3 = router.route("потише")
    assert r3 is not None and r3.command == "volume:down"

    # После volume:down «ещё раз» → volume:down, «верни назад» → volume:up
    mem.remember("volume", "down")
    assert router.route("ещё раз").command == "volume:down"
    assert router.route("верни назад").command == "volume:up"

    # После истечения TTL память очищается
    now[0] += 30.0
    assert router.route("ещё раз") is None


def test_false_trigger_filter():
    for noise in ("", "   ", "а", "ммм", "кхм", "хм...", "?!"):
        assert is_false_trigger_text(noise) is True
    assert is_false_trigger_text("Сакура включи музыку") is False


def test_streaming_chunk_buffer_and_metrics():
    buf320 = StreamingChunkBuffer(chunk_ms=320)
    pcm = (np.zeros(512, dtype=np.int16)).tobytes()  # 32 ms
    emits = 0
    for _ in range(20):  # 640 ms
        if buf320.push_pcm16(pcm) is not None:
            emits += 1
    assert emits == 2

    m = SttMetrics()
    snap = m.record(
        audio_prep_ms=1.5,
        vad_ms=4.2,
        stt_infer_ms=118.4,
        audio_sec=1.8,
        backend="onnx_int8",
        model="v4_rnnt",
        mode="streaming",
    )
    assert snap["gpu_used"] is False
    assert snap["audio_prep_ms"] == 1.5
    assert snap["stt_infer_ms"] == 118.4
    assert 1 <= optimal_cpu_threads() <= 8
