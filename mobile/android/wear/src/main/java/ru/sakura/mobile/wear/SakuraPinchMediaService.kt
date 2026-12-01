package ru.sakura.mobile.wear

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.media.MediaMetadata
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import android.view.KeyEvent
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Optional MediaSession-based Double Pinch wake listener for One UI Watch.
 * When enabled by the user, registers an active paused MediaSession so Samsung's
 * native Double Pinch gesture triggers gesture_wake over Bluetooth with 0% sensor drain.
 */
class SakuraPinchMediaService : Service() {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
  private var session: MediaSession? = null
  private var lastTriggerMs = 0L

  override fun onCreate() {
    super.onCreate()
    ensureChannel()
    startForegroundCompat()
    setupMediaSession()
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (intent?.action == ACTION_STOP || !isEnabled(this)) {
      stopSelfCleanly()
      return START_NOT_STICKY
    }
    startForegroundCompat()
    updatePausedState()
    return START_STICKY
  }

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onDestroy() {
    scope.cancel()
    session?.let {
      try {
        it.isActive = false
        it.release()
      } catch (_: Exception) {}
    }
    session = null
    super.onDestroy()
  }

  private fun stopSelfCleanly() {
    try {
      stopForeground(STOP_FOREGROUND_REMOVE)
    } catch (_: Exception) {}
    stopSelf()
  }

  private fun setupMediaSession() {
    val ms = MediaSession(this, "SakuraPinchSession")
    @Suppress("DEPRECATION")
    ms.setFlags(
      MediaSession.FLAG_HANDLES_MEDIA_BUTTONS or
        MediaSession.FLAG_HANDLES_TRANSPORT_CONTROLS
    )
    ms.setMetadata(
      MediaMetadata.Builder()
        .putString(MediaMetadata.METADATA_KEY_TITLE, "Sakura Double Pinch")
        .putString(MediaMetadata.METADATA_KEY_ARTIST, "Neural Core Wake")
        .putLong(MediaMetadata.METADATA_KEY_DURATION, 0L)
        .build()
    )
    ms.setCallback(object : MediaSession.Callback() {
      override fun onPlay() = triggerPinchWake("onPlay")
      override fun onPause() = triggerPinchWake("onPause")

      override fun onMediaButtonEvent(mediaButtonIntent: Intent): Boolean {
        val ev = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
          mediaButtonIntent.getParcelableExtra(Intent.EXTRA_KEY_EVENT, KeyEvent::class.java)
        } else {
          @Suppress("DEPRECATION")
          mediaButtonIntent.getParcelableExtra(Intent.EXTRA_KEY_EVENT)
        }
        if (ev != null && ev.action == KeyEvent.ACTION_DOWN) {
          when (ev.keyCode) {
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE,
            KeyEvent.KEYCODE_MEDIA_PLAY,
            KeyEvent.KEYCODE_MEDIA_PAUSE,
            KeyEvent.KEYCODE_HEADSETHOOK -> {
              triggerPinchWake("key_${ev.keyCode}")
              return true
            }
          }
        }
        return super.onMediaButtonEvent(mediaButtonIntent)
      }
    })
    ms.isActive = true
    session = ms
    promoteToMediaButtonSession()
    Log.i("SakuraWatch", "Double Pinch MediaSession active")
  }

  private fun promoteToMediaButtonSession() {
    updateState(PlaybackState.STATE_PLAYING)
    scope.launch {
      try {
        val sampleRate = 16000
        val minBytes = AudioTrack.getMinBufferSize(
          sampleRate,
          AudioFormat.CHANNEL_OUT_MONO,
          AudioFormat.ENCODING_PCM_16BIT
        ).coerceAtLeast(640)
        val silence = ByteArray(minBytes)
        val track = AudioTrack.Builder()
          .setAudioAttributes(
            AudioAttributes.Builder()
              .setUsage(AudioAttributes.USAGE_MEDIA)
              .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
              .build()
          )
          .setAudioFormat(
            AudioFormat.Builder()
              .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
              .setSampleRate(sampleRate)
              .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
              .build()
          )
          .setBufferSizeInBytes(silence.size)
          .setTransferMode(AudioTrack.MODE_STATIC)
          .build()
        track.write(silence, 0, silence.size)
        track.play()
        kotlinx.coroutines.delay(80L)
        track.stop()
        track.release()
      } catch (e: Exception) {
        Log.w("SakuraWatch", "Silent media-session promotion pulse failed", e)
      } finally {
        updatePausedState()
      }
    }
  }

  private fun updatePausedState() = updateState(PlaybackState.STATE_PAUSED)

  private fun updateState(playbackState: Int) {
    val actions = PlaybackState.ACTION_PLAY or
      PlaybackState.ACTION_PAUSE or
      PlaybackState.ACTION_PLAY_PAUSE or
      PlaybackState.ACTION_STOP
    val state = PlaybackState.Builder()
      .setActions(actions)
      .setState(playbackState, 0L, 0f, SystemClock.elapsedRealtime())
      .build()
    session?.setPlaybackState(state)
  }

  private fun triggerPinchWake(reason: String) {
    val now = SystemClock.elapsedRealtime()
    if (now - lastTriggerMs < 1200L) return
    lastTriggerMs = now
    updatePausedState()
    Log.i("SakuraWatch", "Double Pinch gesture triggered ($reason)")
    SakuraGestureDispatcher.vibrateShort(this)
    scope.launch {
      val delivered = SakuraGestureDispatcher.sendGestureWakeBlocking(
        applicationContext,
        source = "watch_pinch"
      )
      if (!delivered) {
        SakuraGestureDispatcher.launchLocalVoiceFallback(applicationContext)
      }
    }
  }

  private fun ensureChannel() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val nm = getSystemService(NotificationManager::class.java) ?: return
    if (nm.getNotificationChannel(CHANNEL_ID) == null) {
      nm.createNotificationChannel(
        NotificationChannel(
          CHANNEL_ID,
          "Sakura Double Pinch",
          NotificationManager.IMPORTANCE_MIN
        ).apply {
          description = "Позволяет пробуждать Сакуру системным двойным щипком"
          setShowBadge(false)
          setSound(null, null)
          enableVibration(false)
        }
      )
    }
  }

  private fun startForegroundCompat() {
    val openIntent = Intent(this, MainActivity::class.java).apply {
      putExtra(MainActivity.EXTRA_AUTO_LISTEN, false)
    }
    val pi = PendingIntent.getActivity(
      this,
      4420,
      openIntent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    val notif = Notification.Builder(this, CHANNEL_ID)
      .setSmallIcon(R.drawable.ic_sakura_launcher)
      .setContentTitle("Sakura Pinch Ready")
      .setContentText("Двойной щипок пробуждает Сакуру")
      .setOngoing(true)
      .setShowWhen(false)
      .setContentIntent(pi)
      .build()
    try {
      startForeground(NOTIFICATION_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
    } catch (e: Exception) {
      Log.w("SakuraWatch", "Failed to promote pinch service to foreground", e)
    }
  }

  companion object {
    private const val CHANNEL_ID = "sakura_pinch_wake_v1"
    private const val NOTIFICATION_ID = 4420
    const val PREF_PINCH_WAKE_ENABLED = "pinch_wake_enabled"
    const val ACTION_STOP = "ru.sakura.mobile.wear.PINCH_STOP"

    fun isEnabled(context: Context): Boolean =
      context.getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
        .getBoolean(PREF_PINCH_WAKE_ENABLED, false)

    fun setEnabled(context: Context, enabled: Boolean) {
      context.getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
        .edit()
        .putBoolean(PREF_PINCH_WAKE_ENABLED, enabled)
        .apply()
      sync(context)
    }

    fun sync(context: Context) {
      val intent = Intent(context, SakuraPinchMediaService::class.java)
      if (isEnabled(context)) {
        try {
          context.startForegroundService(intent)
        } catch (_: Exception) {
          try {
            context.startService(intent)
          } catch (_: Exception) {}
        }
      } else {
        try {
          context.stopService(intent)
        } catch (_: Exception) {}
      }
    }
  }
}
