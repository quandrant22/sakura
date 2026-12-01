package ru.sakura.mobile.wear

import android.app.Activity
import android.os.Build
import android.os.Bundle
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Instant transparent entry point compatible with Galaxy Watch 4 Knock-Knock gesture.
 * Vibrates briefly, sends gesture_wake over Bluetooth to A34 (which routes to PC or Phone),
 * or falls back to local watch voice mode if A34 is unreachable.
 */
class SakuraGestureActivity : Activity() {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    disableTransition()
    SakuraGestureDispatcher.vibrateShort(this)

    scope.launch {
      val delivered = SakuraGestureDispatcher.sendGestureWakeBlocking(
        applicationContext,
        source = "watch_knock"
      )
      runOnUiThread {
        if (!delivered) {
          SakuraGestureDispatcher.launchLocalVoiceFallback(this@SakuraGestureActivity)
        }
        finish()
        disableTransition()
      }
    }
  }

  override fun onDestroy() {
    scope.cancel()
    super.onDestroy()
  }

  @Suppress("DEPRECATION")
  private fun disableTransition() {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
      overrideActivityTransition(OVERRIDE_TRANSITION_OPEN, 0, 0)
      overrideActivityTransition(OVERRIDE_TRANSITION_CLOSE, 0, 0)
    } else {
      overridePendingTransition(0, 0)
    }
  }
}
