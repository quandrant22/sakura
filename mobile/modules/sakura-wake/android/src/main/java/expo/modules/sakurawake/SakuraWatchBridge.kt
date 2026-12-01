package expo.modules.sakurawake

import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Task
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.DataItem
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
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

  fun handleIncomingRequest(context: Context, json: String) {
    val listener = requestListener
    if (listener != null) {
      listener.invoke(json)
      return
    }
    pendingRequests.add(json)
    // Ensure background bridge service is running and reply immediately to sync if cached
    SakuraClanService.start(context)
    try {
      val obj = JSONObject(json)
      if (obj.optString("type") == "sync" || obj.optString("kind") == "sync") {
        val cached = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
          .getString(KEY_LAST_TELEMETRY, null)
        if (!cached.isNullOrBlank()) {
          sendTelemetry(context, cached, pushMessage = true)
        }
      }
    } catch (_: Exception) {}
  }

  fun emitTelemetry(json: String) {
    telemetryListener?.invoke(json)
  }

  fun sendTelemetry(
    context: Context,
    json: String,
    pushMessage: Boolean = true
  ): Task<DataItem> {
    val payload = JSONObject(json)
    val serialized = payload.toString()
    context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
      .edit()
      .putString(KEY_LAST_TELEMETRY, serialized)
      .apply()

    val request = PutDataMapRequest.create("/sakura/telemetry").apply {
      dataMap.putString("json", serialized)
      dataMap.putLong("timestamp", System.currentTimeMillis())
    }.asPutDataRequest().setUrgent()

    val dataTask = Wearable.getDataClient(context).putDataItem(request)
      .addOnSuccessListener { item ->
        Log.i("SakuraWatch", "Published telemetry DataItem path=${item.uri.path}")
      }
      .addOnFailureListener { error ->
        Log.e("SakuraWatch", "Failed to publish telemetry DataItem", error)
      }

    if (pushMessage) {
      Wearable.getNodeClient(context).connectedNodes
        .addOnSuccessListener { nodes ->
          val nearby = nodes.filter { it.isNearby }.ifEmpty { nodes }
          val bytes = serialized.toByteArray(Charsets.UTF_8)
          for (node in nearby) {
            Wearable.getMessageClient(context)
              .sendMessage(node.id, "/sakura/telemetry", bytes)
              .addOnSuccessListener {
                Log.i(
                  "SakuraWatch",
                  "Pushed telemetry BT MessageClient to node=${node.displayName} (${node.id}) nearby=${node.isNearby}"
                )
              }
              .addOnFailureListener { err ->
                Log.w("SakuraWatch", "Failed BT MessageClient telemetry push to ${node.id}", err)
              }
          }
        }
    }

    return dataTask
  }

  fun sendReply(context: Context, text: String): Boolean {
    val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
    val nearby = nodes.filter { it.isNearby }.ifEmpty { nodes }
    val bytes = text.toByteArray(Charsets.UTF_8)
    for (node in nearby) {
      Tasks.await(
        Wearable.getMessageClient(context).sendMessage(node.id, "/sakura/watch/reply", bytes)
      )
      Log.i("SakuraWatch", "Sent reply to watch node=${node.displayName} nearby=${node.isNearby}")
    }
    return nearby.isNotEmpty()
  }
}
