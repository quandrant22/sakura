package ru.sakura.mobile.wear

import android.Manifest
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.Color
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.util.Locale

enum class CoreState(val label: String, val color: Color) {
  WAITING("Ожидание // Offline", Color(0xFFFF85B8)),
  IDLE("Рядом // IDLE", Color(0xFFFF64A4)),
  LISTENING("Слушаю…", Color(0xFF72EFFF)),
  THINKING("Думаю…", Color(0xFFC584FF)),
  SPEAKING("Отвечаю…", Color(0xFFFF85B8)),
  ALERT("Тревога", Color(0xFFFF5C7A)),
  AOD("AOD", Color(0xFFFF85B8))
}

private const val REQUEST_AUDIO_PERMISSION = 1001
private val MIR_PAY_PACKAGES = listOf("ru.nspk.mirpay.wear", "ru.nspk.mirpay")

data class Telemetry(
  val pcOnline: Boolean = false,
  val pcCpu: Int? = null,
  val pcTemp: Double? = null,
  val pcGpu: Int? = null,
  val pcRam: Int? = null,
  val mostechOnline: Boolean = false,
  val mostechCpu: Int? = null,
  val mostechTemp: Double? = null,
  val phoneBattery: Int? = null,
  val phoneLink: String = "unknown",
  val watchBattery: Int? = null,
  val heartRate: Int? = null,
  val steps: Int? = null,
  val vpsOnline: Boolean = false,
  val ping: Int? = null,
  val gemini: String = "offline"
)

class MainActivity : ComponentActivity(), SensorEventListener {
  private var speech: SpeechRecognizer? = null
  private val state = mutableStateOf(CoreState.WAITING)
  private val ambient = mutableStateOf(false)
  private val rms = mutableFloatStateOf(0f)
  private val telemetry = mutableStateOf(Telemetry())
  private val replyText = mutableStateOf("")
  private val hasMirPay = mutableStateOf(false)
  private val pinchWakeMode = mutableStateOf(PinchWakeMode.ALWAYS)
  private var batteryReceiverRegistered = false
  private var sensorManager: SensorManager? = null
  private var autoDismissJob: Job? = null
  private var pendingAutoListen = false

  private val telemetryReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
      val json = intent.getStringExtra(SakuraWearListenerService.EXTRA_TELEMETRY).orEmpty()
      if (json.isNotEmpty()) applyTelemetry(json)
    }
  }

  private val batteryReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
      updateWatchBattery(intent)
    }
  }

  private val replyReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
      val reply = intent.getStringExtra(SakuraWearListenerService.EXTRA_REPLY).orEmpty()
      replyText.value = reply
      state.value = CoreState.SPEAKING
      scheduleSoftReturnToWatchFace()
    }
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    disableWindowTransition()

    ContextCompat.registerReceiver(
      this,
      telemetryReceiver,
      IntentFilter(SakuraWearListenerService.ACTION_TELEMETRY),
      ContextCompat.RECEIVER_NOT_EXPORTED
    )
    ContextCompat.registerReceiver(
      this,
      replyReceiver,
      IntentFilter(SakuraWearListenerService.ACTION_REPLY),
      ContextCompat.RECEIVER_NOT_EXPORTED
    )
    val initialBattery = ContextCompat.registerReceiver(
      this,
      batteryReceiver,
      IntentFilter(Intent.ACTION_BATTERY_CHANGED),
      ContextCompat.RECEIVER_NOT_EXPORTED
    )
    batteryReceiverRegistered = true
    updateWatchBattery(initialBattery)
    hasMirPay.value = checkMirPayInstalled()
    pinchWakeMode.value = SakuraPinchSensorService.getMode(this)
    SakuraPinchSensorService.sync(this)
    sensorManager = getSystemService(SensorManager::class.java)
    registerPassiveSensors()

    val savedTelemetry = getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
      .getString(SakuraWearListenerService.EXTRA_TELEMETRY, null)
    if (savedTelemetry != null) {
      applyTelemetry(savedTelemetry)
      Log.i("SakuraWatch", "Restored clan telemetry from SharedPreferences")
    }
    loadExistingTelemetry()

    setContent {
      val coreState by state
      val isAmbient by ambient
      val level by rms
      val data by telemetry
      val reply by replyText
      val mirPayVisible by hasMirPay
      val pinchMode by pinchWakeMode
      SakuraCoreScreen(
        state = if (isAmbient) CoreState.AOD else coreState,
        audioLevel = level,
        telemetry = data,
        reply = reply,
        showMirPayShortcut = mirPayVisible,
        pinchWakeBadge = pinchMode.badge,
        pinchWakeActive = pinchMode != PinchWakeMode.OFF,
        onTapOrb = { handleOrbTap() },
        onTogglePinchWake = { cyclePinchWakeMode() },
        onOpenMirPay = { launchMirPay() }
      )
    }

    lifecycleScope.launch {
      while (true) {
        publishHealthSnapshot()
        delay(300_000L)
      }
    }

    pendingAutoListen = shouldAutoListen(intent)
    if (pendingAutoListen) {
      pendingAutoListen = false
      requestSpeech()
    }
  }

  private fun shouldAutoListen(intent: Intent?): Boolean {
    if (intent == null) return true
    if (intent.hasExtra(EXTRA_AUTO_LISTEN)) {
      return intent.getBooleanExtra(EXTRA_AUTO_LISTEN, true)
    }
    return intent.action == Intent.ACTION_ASSIST || intent.action == Intent.ACTION_MAIN
  }

  private fun handleOrbTap() {
    autoDismissJob?.cancel()
    if (state.value == CoreState.SPEAKING && replyText.value.isNotBlank()) {
      returnToWatchFace()
      return
    }
    requestSpeech()
  }

  private fun scheduleSoftReturnToWatchFace() {
    autoDismissJob?.cancel()
    autoDismissJob = lifecycleScope.launch {
      delay(9_000L)
      if (state.value == CoreState.SPEAKING) {
        returnToWatchFace()
      }
    }
  }

  private fun returnToWatchFace() {
    autoDismissJob?.cancel()
    finish()
    disableWindowTransition()
  }

  @Suppress("DEPRECATION")
  private fun disableWindowTransition() {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
      overrideActivityTransition(OVERRIDE_TRANSITION_OPEN, 0, 0)
      overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, 0, 0)
    } else {
      overridePendingTransition(0, 0)
    }
  }

  private fun resolveMirPayPackage(): String? {
    for (pkg in MIR_PAY_PACKAGES) {
      try {
        packageManager.getPackageInfo(pkg, PackageManager.PackageInfoFlags.of(0))
        return pkg
      } catch (_: Exception) {}
    }
    return null
  }

  private fun checkMirPayInstalled(): Boolean = resolveMirPayPackage() != null

  private fun launchMirPay() {
    val pkg = resolveMirPayPackage() ?: return
    val mirIntent = packageManager.getLaunchIntentForPackage(pkg) ?: return
    mirIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    startActivity(mirIntent)
  }

  private fun cyclePinchWakeMode() {
    val next = pinchWakeMode.value.next()
    pinchWakeMode.value = next
    SakuraPinchSensorService.setMode(this, next)
    SakuraGestureDispatcher.vibrateShort(this)
  }

  private fun registerPassiveSensors() {
    val mgr = sensorManager ?: return
    if (ContextCompat.checkSelfPermission(this, Manifest.permission.BODY_SENSORS) == PackageManager.PERMISSION_GRANTED) {
      mgr.getDefaultSensor(Sensor.TYPE_HEART_RATE)?.let {
        mgr.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL)
      }
    }
    if (ContextCompat.checkSelfPermission(this, Manifest.permission.ACTIVITY_RECOGNITION) == PackageManager.PERMISSION_GRANTED) {
      mgr.getDefaultSensor(Sensor.TYPE_STEP_COUNTER)?.let {
        mgr.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL)
      }
    }
  }

  override fun onSensorChanged(event: SensorEvent) {
    val raw = event.values.firstOrNull()?.toInt() ?: return
    if (raw <= 0) return
    when (event.sensor.type) {
      Sensor.TYPE_HEART_RATE -> {
        if (telemetry.value.heartRate != raw) {
          telemetry.value = telemetry.value.copy(heartRate = raw)
        }
      }
      Sensor.TYPE_STEP_COUNTER -> {
        if (telemetry.value.steps != raw) {
          telemetry.value = telemetry.value.copy(steps = raw)
        }
      }
    }
  }

  override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

  private fun applyTelemetry(json: String) {
    try {
      val root = JSONObject(json)
      val pc = root.optJSONObject("pc")
      val mostech = root.optJSONObject("mostech")
      val phone = root.optJSONObject("phone")
      val watch = root.optJSONObject("watch")
      val vps = root.optJSONObject("vpsInfo") ?: root.optJSONObject("vps")
      fun intValue(source: JSONObject?, key: String): Int? =
        source?.opt(key)?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()
      fun doubleValue(source: JSONObject?, key: String): Double? =
        source?.opt(key)?.takeIf { it != JSONObject.NULL }?.toString()?.toDoubleOrNull()

      val a34Online = root.optString("a34", "").equals("ON", ignoreCase = true)
      val vpsOnline = root.optString("vps", "").equals("ON", ignoreCase = true) ||
        vps?.optBoolean("online", false) == true
      val mostechOnline = root.optBoolean("mostechOnline", false) ||
        mostech?.optBoolean("online", false) == true
      telemetry.value = Telemetry(
        pcOnline = pc?.optBoolean("online", false) == true,
        pcCpu = intValue(pc, "cpu") ?: root.opt("pcCpu")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull(),
        pcTemp = doubleValue(pc, "temp") ?: root.opt("pcTemp")?.takeIf { it != JSONObject.NULL }?.toString()?.toDoubleOrNull(),
        pcGpu = intValue(pc, "gpu"),
        pcRam = intValue(pc, "ram"),
        mostechOnline = mostechOnline,
        mostechCpu = intValue(mostech, "cpu") ?: root.opt("mostechCpu")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull(),
        mostechTemp = doubleValue(mostech, "temp") ?: root.opt("mostechTemp")?.takeIf { it != JSONObject.NULL }?.toString()?.toDoubleOrNull(),
        phoneBattery = intValue(phone, "battery") ?: root.opt("a34Battery")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull(),
        phoneLink = if (a34Online) "online" else phone?.optString("link", "unknown").orEmpty(),
        watchBattery = telemetry.value.watchBattery ?: intValue(watch, "battery"),
        heartRate = telemetry.value.heartRate ?: intValue(watch, "heartRate"),
        steps = telemetry.value.steps ?: intValue(watch, "steps"),
        vpsOnline = vpsOnline,
        ping = intValue(vps, "ping") ?: root.opt("vpsPing")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull(),
        gemini = vps?.optString("gemini", if (vpsOnline) "ready" else "offline")
          ?: if (vpsOnline) "ready" else "offline"
      )

      if (state.value !in setOf(CoreState.LISTENING, CoreState.THINKING, CoreState.SPEAKING)) {
        state.value = when (root.optString("state", "idle").lowercase(Locale.ROOT)) {
          "listening" -> CoreState.LISTENING
          "thinking" -> CoreState.THINKING
          "speaking" -> CoreState.SPEAKING
          "alert" -> CoreState.ALERT
          else -> if (vpsOnline) CoreState.IDLE else CoreState.WAITING
        }
      }
    } catch (error: Exception) {
      Log.e("SakuraWatch", "Failed to parse clan telemetry", error)
    }
  }

  private fun loadExistingTelemetry() {
    lifecycleScope.launch(Dispatchers.IO) {
      try {
        val items = Tasks.await(Wearable.getDataClient(this@MainActivity).getDataItems())
        val totalItems = items.count
        var newestJson: String? = null
        var newestTimestamp = Long.MIN_VALUE
        var telemetryItems = 0
        try {
          for (item in items) {
            if (item.uri.path != "/sakura/telemetry") continue
            telemetryItems += 1
            val map = DataMapItem.fromDataItem(item).dataMap
            val timestamp = map.getLong("timestamp", 0L)
            if (timestamp >= newestTimestamp) {
              newestTimestamp = timestamp
              newestJson = map.getString("json")
            }
          }
        } finally {
          items.release()
        }
        if (newestJson != null) {
          withContext(Dispatchers.Main) {
            applyTelemetry(newestJson)
            Log.i("SakuraWatch", "Loaded existing clan telemetry from Data Layer items=$telemetryItems")
          }
        } else {
          Log.i("SakuraWatch", "No existing clan telemetry DataItem among $totalItems items")
        }
      } catch (error: Exception) {
        Log.e("SakuraWatch", "Failed to read existing clan telemetry", error)
      }
    }
  }

  private fun requestTelemetrySync() {
    lifecycleScope.launch(Dispatchers.IO) {
      SakuraWearListenerService.requestSyncFromPhone(this@MainActivity)
    }
  }

  private fun updateWatchBattery(batteryIntent: Intent? = null) {
    val manager = getSystemService(BatteryManager::class.java)
    val property = manager?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
    val intentLevel = batteryIntent?.let { intent ->
      val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
      val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
      if (level >= 0 && scale > 0) (level * 100) / scale else -1
    } ?: -1
    val battery = property.takeIf { it in 0..100 } ?: intentLevel.takeIf { it in 0..100 }
    if (battery != null && telemetry.value.watchBattery != battery) {
      telemetry.value = telemetry.value.copy(watchBattery = battery)
    }
  }

  private fun publishHealthSnapshot() {
    val batteryManager = getSystemService(BatteryManager::class.java)
    val battery = batteryManager?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
    val request = PutDataMapRequest.create("/sakura/watch/health").apply {
      dataMap.putInt("battery", battery)
      dataMap.putInt("heartRate", telemetry.value.heartRate ?: -1)
      dataMap.putInt("steps", telemetry.value.steps ?: -1)
      dataMap.putLong("timestamp", System.currentTimeMillis())
    }.asPutDataRequest().setUrgent()
    Wearable.getDataClient(this).putDataItem(request)
      .addOnFailureListener { error -> Log.e("SakuraWatch", "Failed to publish watch health", error) }
  }

  override fun onDestroy() {
    autoDismissJob?.cancel()
    sensorManager?.unregisterListener(this)
    unregisterReceiver(telemetryReceiver)
    unregisterReceiver(replyReceiver)
    if (batteryReceiverRegistered) unregisterReceiver(batteryReceiver)
    speech?.destroy()
    super.onDestroy()
  }

  override fun onPause() {
    ambient.value = true
    rms.floatValue = 0f
    super.onPause()
  }

  override fun onResume() {
    super.onResume()
    ambient.value = false
    updateWatchBattery()
    requestTelemetrySync()
    publishHealthSnapshot()
  }

  override fun onNewIntent(intent: Intent) {
    super.onNewIntent(intent)
    setIntent(intent)
    disableWindowTransition()
    if (shouldAutoListen(intent)) requestSpeech()
  }

  private fun requestSpeech() {
    autoDismissJob?.cancel()
    if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
      requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST_AUDIO_PERMISSION)
    } else {
      startListening()
    }
  }

  override fun onRequestPermissionsResult(
    requestCode: Int,
    permissions: Array<String>,
    grantResults: IntArray
  ) {
    super.onRequestPermissionsResult(requestCode, permissions, grantResults)
    if (requestCode != REQUEST_AUDIO_PERMISSION) return
    if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
      startListening()
    } else {
      state.value = CoreState.WAITING
      replyText.value = "Нужен доступ к микрофону"
    }
  }

  private fun startListening() {
    if (!SpeechRecognizer.isRecognitionAvailable(this)) {
      replyText.value = "Распознавание недоступно"
      return
    }
    speech?.destroy()
    speech = SpeechRecognizer.createSpeechRecognizer(this)
    val recognizerIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
      putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
      putExtra(RecognizerIntent.EXTRA_LANGUAGE, "ru-RU")
      putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
      putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
    }
    speech?.setRecognitionListener(object : RecognitionListener {
      override fun onReadyForSpeech(params: Bundle?) {
        replyText.value = ""
        state.value = CoreState.LISTENING
      }
      override fun onBeginningOfSpeech() = Unit
      override fun onRmsChanged(rmsdB: Float) {
        rms.floatValue = ((rmsdB + 2f) / 12f).coerceIn(0f, 1f)
      }
      override fun onBufferReceived(buffer: ByteArray?) = Unit
      override fun onEndOfSpeech() {
        state.value = CoreState.THINKING
        rms.floatValue = 0f
      }
      override fun onError(error: Int) {
        state.value = CoreState.ALERT
        replyText.value = "Не расслышала"
      }
      override fun onResults(results: Bundle) {
        val text = results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
        if (text.isNotBlank()) sendRequest(text)
        else state.value = if (telemetry.value.vpsOnline) CoreState.IDLE else CoreState.WAITING
      }
      override fun onPartialResults(partialResults: Bundle) = Unit
      override fun onEvent(eventType: Int, params: Bundle?) = Unit
    })
    speech?.startListening(recognizerIntent)
  }

  private fun sendRequest(text: String) {
    state.value = CoreState.THINKING
    lifecycleScope.launch(Dispatchers.IO) {
      try {
        val json = JSONObject().put("kind", "text").put("text", text).toString()
        val nodes = Tasks.await(Wearable.getNodeClient(this@MainActivity).connectedNodes)
        val nearby = nodes.filter { it.isNearby }.ifEmpty { nodes }
        if (nearby.isEmpty()) {
          withContext(Dispatchers.Main) {
            state.value = CoreState.WAITING
            replyText.value = "Телефон не подключен"
          }
          return@launch
        }
        for (node in nearby) {
          Tasks.await(
            Wearable.getMessageClient(this@MainActivity)
              .sendMessage(node.id, "/sakura/watch/request", json.toByteArray(Charsets.UTF_8))
          )
          Log.i("SakuraWatch", "Sent voice text request to BT node=${node.displayName} nearby=${node.isNearby}")
        }
      } catch (error: Exception) {
        Log.e("SakuraWatch", "Failed to send voice request to phone", error)
        withContext(Dispatchers.Main) {
          state.value = CoreState.WAITING
          replyText.value = "Не удалось связаться с телефоном"
        }
      }
    }
  }

  companion object {
    const val EXTRA_AUTO_LISTEN = "auto_listen"
  }
}
