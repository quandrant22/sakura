package ru.sakura.mobile.wear

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlin.math.sqrt

enum class PinchWakeMode(val prefValue: String, val badge: String) {
  OFF("off", "PINCH OFF"),
  SCREEN("screen", "PINCH SCR"),
  ALWAYS("always", "PINCH ALL");

  fun next(): PinchWakeMode = when (this) {
    OFF -> SCREEN
    SCREEN -> ALWAYS
    ALWAYS -> OFF
  }

  companion object {
    fun fromPref(raw: String?): PinchWakeMode =
      entries.firstOrNull { it.prefValue == raw } ?: ALWAYS
  }
}

/**
 * Pure state machine detecting a crisp double-pinch micro-impulse sequence
 * on Linear Acceleration (m/s^2) while rejecting wrist rotation via Gyroscope (rad/s).
 */
class DoublePinchDetector(
  private val logger: (String) -> Unit = {},
  private val onDoublePinch: () -> Unit
) {
  private enum class Phase {
    IDLE,
    IN_FIRST_PEAK,
    WAIT_SECOND,
    IN_SECOND_PEAK
  }

  private var phase = Phase.IDLE
  private var prevAccelMag = 0f
  private var gyroMag = 0f
  private var gyroSuppressUntilMs = 0L
  private var phaseStartMs = 0L
  private var firstPeakEndMs = 0L
  private var cooldownUntilMs = 0L

  fun onGyro(gx: Float, gy: Float, gz: Float, nowMs: Long) {
    gyroMag = sqrt(gx * gx + gy * gy + gz * gz)
    if (gyroMag > MAX_GYRO_RAD_S) {
      gyroSuppressUntilMs = nowMs + GYRO_SUPPRESS_MS
      if (phase != Phase.IDLE) {
        phase = Phase.IDLE
      }
    }
  }

  fun onLinearAccel(ax: Float, ay: Float, az: Float, nowMs: Long) {
    val mag = sqrt(ax * ax + ay * ay + az * az)
    val delta = mag - prevAccelMag
    prevAccelMag = mag

    if (nowMs < cooldownUntilMs || nowMs < gyroSuppressUntilMs) {
      phase = Phase.IDLE
      return
    }
    if (mag > MAX_PINCH_ACCEL_MS2) {
      // Heavy knock/table slam — reset
      phase = Phase.IDLE
      return
    }

    when (phase) {
      Phase.IDLE -> {
        if (isImpulseStart(mag, delta)) {
          phase = Phase.IN_FIRST_PEAK
          phaseStartMs = nowMs
          logger("Peak1 start mag=${"%.2f".format(mag)} gyro=${"%.2f".format(gyroMag)}")
        }
      }

      Phase.IN_FIRST_PEAK -> {
        if (nowMs - phaseStartMs > MAX_IMPULSE_MS) {
          phase = Phase.IDLE
        } else if (mag < SETTLE_ACCEL_MS2) {
          phase = Phase.WAIT_SECOND
          firstPeakEndMs = nowMs
          logger("Peak1 settled in ${nowMs - phaseStartMs}ms")
        }
      }

      Phase.WAIT_SECOND -> {
        val gap = nowMs - firstPeakEndMs
        if (gap > MAX_GAP_MS) {
          phase = Phase.IDLE
        } else if (gap >= MIN_GAP_MS && isImpulseStart(mag, delta)) {
          phase = Phase.IN_SECOND_PEAK
          phaseStartMs = nowMs
          logger("Peak2 start gap=${gap}ms mag=${"%.2f".format(mag)}")
        }
      }

      Phase.IN_SECOND_PEAK -> {
        if (nowMs - phaseStartMs > MAX_IMPULSE_MS) {
          phase = Phase.IDLE
        } else if (mag < SETTLE_ACCEL_MS2) {
          phase = Phase.IDLE
          cooldownUntilMs = nowMs + COOLDOWN_MS
          logger("Double Pinch detected via IMU! (gyro=${"%.2f".format(gyroMag)})")
          onDoublePinch()
        }
      }
    }
  }

  private fun isImpulseStart(mag: Float, delta: Float): Boolean =
    (mag >= START_ACCEL_MS2 && delta >= MIN_JERK_MS2) || mag >= STRONG_ACCEL_MS2

  companion object {
    private const val START_ACCEL_MS2 = 1.65f
    private const val STRONG_ACCEL_MS2 = 2.25f
    private const val MIN_JERK_MS2 = 0.70f
    private const val SETTLE_ACCEL_MS2 = 0.75f
    private const val MAX_PINCH_ACCEL_MS2 = 11.5f
    private const val MAX_GYRO_RAD_S = 1.9f
    private const val GYRO_SUPPRESS_MS = 350L
    private const val MAX_IMPULSE_MS = 180L
    private const val MIN_GAP_MS = 110L
    private const val MAX_GAP_MS = 560L
    private const val COOLDOWN_MS = 2800L
  }
}

/**
 * Background sensor service that detects real finger Double Pinch on Watch 4
 * without hijacking MediaSession / music controls.
 * Modes:
 * - SCREEN: listens only while watch display is ON (~0% standby battery)
 * - ALWAYS: keeps listening even with watch display OFF (ideal for PC gaming)
 */
class SakuraPinchSensorService : Service(), SensorEventListener {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
  private var sensorManager: SensorManager? = null
  private var linearAccel: Sensor? = null
  private var gyroscope: Sensor? = null
  private var wakeLock: PowerManager.WakeLock? = null
  private var sensorsRegistered = false
  private var screenReceiverRegistered = false

  private val detector = DoublePinchDetector(
    logger = { msg -> Log.d("SakuraPinch", msg) },
    onDoublePinch = {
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
  )

  private val screenReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
      if (getMode(this@SakuraPinchSensorService) != PinchWakeMode.SCREEN) return
      when (intent.action) {
        Intent.ACTION_SCREEN_ON -> registerSensors()
        Intent.ACTION_SCREEN_OFF -> unregisterSensors()
      }
    }
  }

  override fun onCreate() {
    super.onCreate()
    ensureChannel()
    startForegroundCompat()
    sensorManager = getSystemService(SensorManager::class.java)
    linearAccel = sensorManager?.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)
    gyroscope = sensorManager?.getDefaultSensor(Sensor.TYPE_GYROSCOPE)
    val filter = IntentFilter().apply {
      addAction(Intent.ACTION_SCREEN_ON)
      addAction(Intent.ACTION_SCREEN_OFF)
    }
    registerReceiver(screenReceiver, filter)
    screenReceiverRegistered = true
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    val mode = getMode(this)
    if (intent?.action == ACTION_STOP || mode == PinchWakeMode.OFF) {
      stopSelfCleanly()
      return START_NOT_STICKY
    }
    startForegroundCompat()
    applyMode(mode)
    return START_STICKY
  }

  private fun applyMode(mode: PinchWakeMode) {
    when (mode) {
      PinchWakeMode.OFF -> {
        releaseWakeLock()
        unregisterSensors()
        stopSelfCleanly()
      }
      PinchWakeMode.SCREEN -> {
        releaseWakeLock()
        val pm = getSystemService(PowerManager::class.java)
        if (pm?.isInteractive == true) registerSensors() else unregisterSensors()
      }
      PinchWakeMode.ALWAYS -> {
        acquireWakeLock()
        registerSensors()
      }
    }
  }

  private fun acquireWakeLock() {
    if (wakeLock?.isHeld == true) return
    val pm = getSystemService(PowerManager::class.java) ?: return
    wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SakuraWatch:PinchSensor").apply {
      setReferenceCounted(false)
      acquire()
    }
  }

  private fun releaseWakeLock() {
    try {
      if (wakeLock?.isHeld == true) wakeLock?.release()
    } catch (_: Exception) {}
    wakeLock = null
  }

  private fun registerSensors() {
    if (sensorsRegistered) return
    val mgr = sensorManager ?: return
    val accel = linearAccel ?: return
    mgr.registerListener(this, accel, 10_000)
    gyroscope?.let { mgr.registerListener(this, it, 10_000) }
    sensorsRegistered = true
    Log.i("SakuraWatch", "Pinch IMU sensors registered (100Hz)")
  }

  private fun unregisterSensors() {
    if (!sensorsRegistered) return
    sensorManager?.unregisterListener(this)
    sensorsRegistered = false
    Log.i("SakuraWatch", "Pinch IMU sensors unregistered")
  }

  override fun onSensorChanged(event: SensorEvent) {
    val nowMs = SystemClock.elapsedRealtime()
    when (event.sensor.type) {
      Sensor.TYPE_GYROSCOPE ->
        detector.onGyro(event.values[0], event.values[1], event.values[2], nowMs)
      Sensor.TYPE_LINEAR_ACCELERATION ->
        detector.onLinearAccel(event.values[0], event.values[1], event.values[2], nowMs)
    }
  }

  override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onDestroy() {
    unregisterSensors()
    releaseWakeLock()
    if (screenReceiverRegistered) {
      try {
        unregisterReceiver(screenReceiver)
      } catch (_: Exception) {}
      screenReceiverRegistered = false
    }
    scope.cancel()
    super.onDestroy()
  }

  private fun stopSelfCleanly() {
    unregisterSensors()
    releaseWakeLock()
    try {
      stopForeground(STOP_FOREGROUND_REMOVE)
    } catch (_: Exception) {}
    stopSelf()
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
          description = "Детектор двойного щипка для пробуждения Сакуры"
          setShowBadge(false)
          setSound(null, null)
          enableVibration(false)
        }
      )
    }
  }

  private fun startForegroundCompat() {
    val mode = getMode(this)
    val openIntent = Intent(this, MainActivity::class.java).apply {
      putExtra(MainActivity.EXTRA_AUTO_LISTEN, false)
    }
    val pi = PendingIntent.getActivity(
      this,
      4421,
      openIntent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    val notif = Notification.Builder(this, CHANNEL_ID)
      .setSmallIcon(R.drawable.ic_sakura_launcher)
      .setContentTitle("Sakura Pinch (${mode.name})")
      .setContentText(
        if (mode == PinchWakeMode.ALWAYS) "Двойной щипок активен всегда"
        else "Двойной щипок при активном экране"
      )
      .setOngoing(true)
      .setShowWhen(false)
      .setContentIntent(pi)
      .build()
    try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
        startForeground(NOTIFICATION_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
      } else {
        startForeground(NOTIFICATION_ID, notif)
      }
    } catch (e: Exception) {
      Log.w("SakuraWatch", "Failed to promote pinch sensor service to foreground", e)
    }
  }

  companion object {
    private const val CHANNEL_ID = "sakura_pinch_sensor_v1"
    private const val NOTIFICATION_ID = 4421
    const val PREF_PINCH_MODE = "pinch_wake_mode_v2"
    const val ACTION_STOP = "ru.sakura.mobile.wear.PINCH_SENSOR_STOP"

    fun getMode(context: Context): PinchWakeMode {
      val prefs = context.getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
      val raw = prefs.getString(PREF_PINCH_MODE, null)
      if (raw != null) return PinchWakeMode.fromPref(raw)
      return PinchWakeMode.ALWAYS
    }

    fun setMode(context: Context, mode: PinchWakeMode) {
      context.getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
        .edit()
        .putString(PREF_PINCH_MODE, mode.prefValue)
        .apply()
      sync(context)
    }

    fun sync(context: Context) {
      // Stop legacy MediaSession service so music controls are never hijacked
      try {
        context.stopService(Intent(context, SakuraPinchMediaService::class.java))
      } catch (_: Exception) {}

      val intent = Intent(context, SakuraPinchSensorService::class.java)
      if (getMode(context) != PinchWakeMode.OFF) {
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

class SakuraPinchBootReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    when (intent.action) {
      Intent.ACTION_BOOT_COMPLETED,
      Intent.ACTION_MY_PACKAGE_REPLACED -> {
        SakuraPinchSensorService.sync(context.applicationContext)
      }
    }
  }
}
