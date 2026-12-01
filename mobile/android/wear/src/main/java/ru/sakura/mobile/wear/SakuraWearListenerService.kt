package ru.sakura.mobile.wear

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.BatteryManager
import android.util.Log
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.util.Locale

class SakuraWearListenerService : WearableListenerService() {
  private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

  override fun onCreate() {
    super.onCreate()
    SakuraPinchSensorService.sync(applicationContext)
    serviceScope.launch {
      hydrateFromDataLayerAndSync(applicationContext)
    }
  }

  override fun onDestroy() {
    serviceScope.cancel()
    super.onDestroy()
  }

  override fun onDataChanged(dataEvents: DataEventBuffer) {
    for (event in dataEvents) {
      if (event.type != DataEvent.TYPE_CHANGED) continue
      val item = event.dataItem
      if (item.uri.path != "/sakura/telemetry") continue
      val json = DataMapItem.fromDataItem(item).dataMap.getString("json").orEmpty()
      if (json.isNotBlank()) {
        applyTelemetryJson(this, json)
      }
    }
  }

  override fun onMessageReceived(event: MessageEvent) {
    when (event.path) {
      "/sakura/telemetry" -> {
        val json = String(event.data, Charsets.UTF_8)
        Log.i("SakuraWatch", "Received BT telemetry message from node=${event.sourceNodeId}")
        if (json.isNotBlank()) {
          applyTelemetryJson(this, json)
        }
      }
      "/sakura/watch/reply" -> {
        val reply = String(event.data, Charsets.UTF_8)
        Log.i("SakuraWatch", "Received reply from node=${event.sourceNodeId}: ${reply.take(80)}")
        val intent = Intent(ACTION_REPLY)
          .setPackage(packageName)
          .putExtra(EXTRA_REPLY, reply)
        sendBroadcast(intent)
      }
    }
  }

  companion object {
    const val PREFS_NAME = "sakura_watchface"
    const val ACTION_TELEMETRY = "ru.sakura.mobile.wear.TELEMETRY"
    const val ACTION_REPLY = "ru.sakura.mobile.wear.REPLY"
    const val EXTRA_TELEMETRY = "telemetry"
    const val EXTRA_REPLY = "reply"

    fun applyTelemetryJson(context: Context, json: String) {
      try {
        val root = JSONObject(json)
        val pc = root.optJSONObject("pc")
        val mostech = root.optJSONObject("mostech")
        val phone = root.optJSONObject("phone")
        val vps = root.optJSONObject("vpsInfo") ?: root.optJSONObject("vps")
        val vpsOnline = root.optString("vps", "").equals("ON", ignoreCase = true) ||
          vps?.optBoolean("online", false) == true
        val pcOnline = root.optString("pc", "").equals("ON", ignoreCase = true) ||
          pc?.optBoolean("online", false) == true
        val mostechOnline = root.optBoolean("mostechOnline", false) ||
          mostech?.optBoolean("online", false) == true
        val a34Online = root.optString("a34", "").equals("ON", ignoreCase = true) ||
          phone?.optString("link", "").equals("online", ignoreCase = true)

        fun optInt(obj: JSONObject?, key: String): Int? =
          obj?.opt(key)?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()

        val pcCpu = optInt(pc, "cpu") ?: root.opt("pcCpu")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()
        val mostechCpu = optInt(mostech, "cpu") ?: root.opt("mostechCpu")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()
        val phoneBat = optInt(phone, "battery") ?: root.opt("a34Battery")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()
        val vpsPing = optInt(vps, "ping") ?: root.opt("vpsPing")?.takeIf { it != JSONObject.NULL }?.toString()?.toIntOrNull()

        val state = root.optString("state", "idle").lowercase(Locale.ROOT)
        val link = root.optString("link", "unknown")
        val status = root.optString("statusText")
          .takeIf { it.isNotBlank() && it.all { ch -> ch.code < 128 || ch == '·' } }
          ?: when {
            state == "listening" -> "SAKURA · LISTENING"
            state == "thinking" -> "SAKURA · THINKING"
            state == "speaking" -> "SAKURA · SPEAKING"
            state == "alert" -> "SAKURA · ALERT"
            !vpsOnline || link.equals("disconnected", ignoreCase = true) ||
              link.equals("error", ignoreCase = true) -> "SAKURA · STANDBY"
            else -> "SAKURA · ONLINE"
          }

        val pcValue = when {
          pcOnline && pcCpu != null -> "${pcCpu}%"
          pcOnline -> "ON"
          else -> "OFF"
        }
        val mostechValue = when {
          mostechOnline && mostechCpu != null -> "${mostechCpu}%"
          mostechOnline -> "ON"
          else -> "OFF"
        }
        val pcComplication = when {
          pcOnline && mostechOnline -> "PC ${pcCpu?.let { "${it}%" } ?: "ON"}+MT"
          pcOnline -> "PC $pcValue"
          mostechOnline -> "MT $mostechValue"
          else -> "PC OFF"
        }
        val phoneValue = when {
          a34Online && phoneBat != null -> "${phoneBat}%"
          a34Online -> "ON"
          else -> "OFF"
        }
        val vpsValue = when {
          vpsOnline && vpsPing != null -> "${vpsPing}MS"
          vpsOnline -> "ON"
          else -> "OFF"
        }

        val batteryMgr = context.getSystemService(BatteryManager::class.java)
        val localWatchBat = batteryMgr?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
          ?.takeIf { it in 0..100 }

        context.getSharedPreferences(PREFS_NAME, MODE_PRIVATE).edit()
          .putString(EXTRA_TELEMETRY, json)
          .putString("pc", pcValue)
          .putString("mostech", mostechValue)
          .putString("pc_complication", pcComplication)
          .putString("phone", phoneValue)
          .putString("vps", vpsValue)
          .putString("status", status.uppercase(Locale.US))
          .apply {
            if (localWatchBat != null) putInt("watch_battery", localWatchBat)
          }
          .apply()

        BaseSakuraComplicationService.requestUpdateAllProviders(context)

        Log.i(
          "SakuraWatch",
          "Clan telemetry applied: a34=$phoneValue, vps=$vpsValue, pc=$pcValue, mt=$mostechValue, status=$status"
        )
      } catch (error: Exception) {
        Log.e("SakuraWatch", "Failed to apply clan telemetry", error)
      }

      val intent = Intent(ACTION_TELEMETRY)
        .setPackage(context.packageName)
        .putExtra(EXTRA_TELEMETRY, json)
      context.sendBroadcast(intent)
    }

    fun hydrateFromDataLayerAndSync(context: Context) {
      try {
        val items = Tasks.await(Wearable.getDataClient(context).getDataItems())
        var newestJson: String? = null
        var newestTimestamp = Long.MIN_VALUE
        try {
          for (item in items) {
            if (item.uri.path != "/sakura/telemetry") continue
            val map = DataMapItem.fromDataItem(item).dataMap
            val ts = map.getLong("timestamp", 0L)
            if (ts >= newestTimestamp) {
              newestTimestamp = ts
              newestJson = map.getString("json")
            }
          }
        } finally {
          items.release()
        }
        if (!newestJson.isNullOrBlank()) {
          applyTelemetryJson(context, newestJson)
        }
      } catch (e: Exception) {
        Log.w("SakuraWatch", "Failed to read cached DataItems", e)
      }
      requestSyncFromPhone(context)
    }

    fun requestSyncFromPhone(context: Context) {
      try {
        val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
        val nearby = nodes.filter { it.isNearby }.ifEmpty { nodes }
        if (nearby.isEmpty()) {
          Log.w("SakuraWatch", "No connected Bluetooth phone node for sync")
          return
        }
        val payload = """{"type":"sync"}""".toByteArray(Charsets.UTF_8)
        for (node in nearby) {
          Tasks.await(
            Wearable.getMessageClient(context)
              .sendMessage(node.id, "/sakura/watch/request", payload)
          )
          Log.i(
            "SakuraWatch",
            "Sent /sakura/watch/request sync to node=${node.displayName} (${node.id}) nearby=${node.isNearby}"
          )
        }
      } catch (e: Exception) {
        Log.e("SakuraWatch", "Failed to request BT telemetry sync", e)
      }
    }
  }
}
