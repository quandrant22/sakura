package expo.modules.sakurawake

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.util.concurrent.ConcurrentLinkedQueue

object SakuraWatchBridge {
  private const val PREFS_NAME = "sakura_watch_bridge"
  private const val KEY_LAST_TELEMETRY = "last_telemetry_json"

  private val pendingRequests = ConcurrentLinkedQueue<String>()

  @Volatile
  var requestListener: ((String) -> Unit)? = null
    set(value) {
      field = value
      if (value != null) {
        while (true) {
          val next = pendingRequests.poll() ?: break
          value.invoke(next)
        }
      }
    }

  @Volatile
  var telemetryListener: ((String) -> Unit)? = null

  fun getCachedTelemetry(context: Context): String? =
    context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
      .getString(KEY_LAST_TELEMETRY, null)

  fun handleIncomingRequest(context: Context, json: String) {
    val listener = requestListener
    if (listener != null) {
      listener.invoke(json)
      return
    }
    pendingRequests.add(json)
    SakuraClanService.start(context)
    try {
      val obj = JSONObject(json)
      if (obj.optString("type") == "sync" || obj.optString("kind") == "sync") {
        val cached = getCachedTelemetry(context)
        if (!cached.isNullOrBlank()) {
          sendTelemetry(context, cached)
        }
      }
    } catch (_: Exception) {}
  }

  fun emitTelemetry(json: String) {
    telemetryListener?.invoke(json)
  }

  fun sendTelemetry(context: Context, json: String): Boolean {
    val payload = JSONObject(json)
    val serialized = payload.toString()
    context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
      .edit()
      .putString(KEY_LAST_TELEMETRY, serialized)
      .apply()

    val sent = SakuraLinkServer.sendTelemetryJson(serialized)
    if (sent) {
      Log.i("SakuraLink", "Sent clan telemetry snapshot over Bluetooth RFCOMM")
    }
    return sent
  }

  fun sendReply(text: String, state: String = "speaking"): Boolean {
    val sent = SakuraLinkServer.sendReply(text, state)
    if (sent) {
      Log.i("SakuraLink", "Sent reply to Watch over Bluetooth RFCOMM (${text.take(60)})")
    }
    return sent
  }

  fun sendState(state: String): Boolean = SakuraLinkServer.sendState(state)
}
