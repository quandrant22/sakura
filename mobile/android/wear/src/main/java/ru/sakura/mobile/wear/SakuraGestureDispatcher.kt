package ru.sakura.mobile.wear

import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject

/**
 * Shared Bluetooth gesture_wake dispatcher used by both Knock-Knock (SakuraGestureActivity)
 * and Double Pinch (SakuraPinchMediaService).
 */
object SakuraGestureDispatcher {
  fun vibrateShort(context: Context) {
    try {
      val vibrator = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        context.getSystemService(VibratorManager::class.java)?.defaultVibrator
      } else {
        @Suppress("DEPRECATION")
        context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
      }
      vibrator?.vibrate(VibrationEffect.createOneShot(45L, VibrationEffect.DEFAULT_AMPLITUDE))
    } catch (_: Exception) {}
  }

  /**
   * Sends gesture_wake over Bluetooth to connected A34 node(s).
   * Returns true if delivered to at least one connected node.
   */
  fun sendGestureWakeBlocking(context: Context, source: String): Boolean {
    return try {
      val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
      val nearby = nodes.filter { it.isNearby }.ifEmpty { nodes }
      if (nearby.isEmpty()) {
        Log.w("SakuraWatch", "gesture_wake ($source): no connected BT nodes")
        return false
      }
      val payload = JSONObject()
        .put("type", "gesture_wake")
        .put("source", source)
        .put("timestamp", System.currentTimeMillis())
        .toString()
        .toByteArray(Charsets.UTF_8)
      var delivered = false
      for (node in nearby) {
        Tasks.await(
          Wearable.getMessageClient(context)
            .sendMessage(node.id, "/sakura/watch/request", payload)
        )
        Log.i(
          "SakuraWatch",
          "Sent gesture_wake ($source) over BT to node=${node.displayName} (${node.id}) nearby=${node.isNearby}"
        )
        delivered = true
      }
      delivered
    } catch (e: Exception) {
      Log.e("SakuraWatch", "gesture_wake ($source) send failed", e)
      false
    }
  }

  fun launchLocalVoiceFallback(context: Context) {
    val fallback = Intent(context, MainActivity::class.java).apply {
      addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
      putExtra(MainActivity.EXTRA_AUTO_LISTEN, true)
    }
    context.startActivity(fallback)
  }
}
