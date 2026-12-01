package expo.modules.sakurawake

import android.util.Log
import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService

class SakuraWatchListenerService : WearableListenerService() {
  override fun onDataChanged(dataEvents: com.google.android.gms.wearable.DataEventBuffer) {
    for (event in dataEvents) {
      if (event.type != DataEvent.TYPE_CHANGED) continue
      val item = event.dataItem
      if (item.uri.path == "/sakura/watch/health") {
        val map = DataMapItem.fromDataItem(item).dataMap
        val json = org.json.JSONObject()
          .put("battery", map.getInt("battery", -1).takeIf { it >= 0 })
          .put("heartRate", map.getInt("heartRate", -1).takeIf { it >= 0 })
          .put("steps", map.getInt("steps", -1).takeIf { it >= 0 })
          .put("timestamp", map.getLong("timestamp", 0L))
          .toString()
        SakuraWatchBridge.emitTelemetry(json)
      }
    }
  }

  override fun onMessageReceived(event: MessageEvent) {
    if (event.path == "/sakura/watch/request") {
      val payload = String(event.data, Charsets.UTF_8)
      Log.i("SakuraWatch", "Received watch request from node=${event.sourceNodeId}: $payload")
      SakuraWatchBridge.handleIncomingRequest(applicationContext, payload)
    }
  }
}
