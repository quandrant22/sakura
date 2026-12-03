package ru.sakura.mobile.wear

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File

/**
 * Direct on-watch AAC audio recorder (works 100% offline without Wi-Fi or Google Speech UI).
 * Streams live amplitude to the OpenGL Orb and supports instant stop-on-second-pinch or auto-silence VAD.
 */
class SakuraWatchAudioRecorder(
  private val context: Context,
  private val scope: CoroutineScope,
  private val onAmplitude: (Float) -> Unit,
  private val onAutoSilenceStop: () -> Unit
) {
  private var recorder: MediaRecorder? = null
  private var outFile: File? = null
  private var meterJob: Job? = null
  private var recording = false

  fun isRecording(): Boolean = recording

  fun start(): Boolean {
    if (recording) return true
    val file = File(context.cacheDir, "sakura_watch_voice.m4a")
    if (file.exists()) file.delete()
    outFile = file

    val rec = try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        MediaRecorder(context)
      } else {
        @Suppress("DEPRECATION")
        MediaRecorder()
      }
    } catch (e: Exception) {
      Log.e("SakuraWatch", "Failed to create MediaRecorder", e)
      return false
    }

    return try {
      rec.setAudioSource(MediaRecorder.AudioSource.MIC)
      rec.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
      rec.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
      rec.setAudioSamplingRate(16_000)
      rec.setAudioEncodingBitRate(32_000)
      rec.setAudioChannels(1)
      rec.setOutputFile(file.absolutePath)
      rec.prepare()
      rec.start()
      recorder = rec
      recording = true
      startMetering()
      true
    } catch (e: Exception) {
      Log.e("SakuraWatch", "Failed to start MediaRecorder", e)
      try {
        rec.release()
      } catch (_: Exception) {}
      recorder = null
      recording = false
      false
    }
  }

  private fun startMetering() {
    meterJob?.cancel()
    meterJob = scope.launch(Dispatchers.Main) {
      val startedAt = SystemClock.elapsedRealtime()
      var lastSpeechAt = startedAt
      var heardSpeech = false
      while (isActive && recording) {
        val amp = try {
          recorder?.maxAmplitude ?: 0
        } catch (_: Exception) {
          0
        }
        val norm = (amp / 14_000f).coerceIn(0f, 1f)
        onAmplitude(norm)

        val now = SystemClock.elapsedRealtime()
        val elapsed = now - startedAt
        if (amp > 1200) {
          heardSpeech = true
          lastSpeechAt = now
        }
        val quietFor = now - lastSpeechAt
        if (elapsed >= 11_000L ||
          (heardSpeech && quietFor >= 1_650L && elapsed >= 1_000L) ||
          (!heardSpeech && elapsed >= 5_500L)
        ) {
          onAutoSilenceStop()
          break
        }
        delay(75L)
      }
    }
  }

  suspend fun stopAndReadBase64(): String? = withContext(Dispatchers.IO) {
    meterJob?.cancel()
    meterJob = null
    if (!recording) return@withContext null
    recording = false

    val rec = recorder
    recorder = null
    try {
      rec?.stop()
    } catch (_: Exception) {}
    try {
      rec?.release()
    } catch (_: Exception) {}

    withContext(Dispatchers.Main) { onAmplitude(0f) }

    val file = outFile
    outFile = null
    if (file == null || !file.exists()) return@withContext null
    val bytes = try {
      file.readBytes()
    } catch (_: Exception) {
      null
    } finally {
      try {
        file.delete()
      } catch (_: Exception) {}
    }
    if (bytes == null || bytes.size < 600) return@withContext null
    Base64.encodeToString(bytes, Base64.NO_WRAP)
  }

  fun cancel() {
    meterJob?.cancel()
    meterJob = null
    recording = false
    val rec = recorder
    recorder = null
    try {
      rec?.stop()
    } catch (_: Exception) {}
    try {
      rec?.release()
    } catch (_: Exception) {}
    outFile?.delete()
    outFile = null
    onAmplitude(0f)
  }
}
