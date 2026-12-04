package expo.modules.sakurawake

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * Automatically starts SakuraClanService after phone reboot or APK update
 * so the Galaxy Watch 4 Bluetooth RFCOMM bridge and native VPS transport
 * remain alive 24/7 on Samsung One UI without manually opening the UI.
 */
class BootCompletedReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    val action = intent.action ?: return
    if (action == Intent.ACTION_BOOT_COMPLETED ||
      action == Intent.ACTION_LOCKED_BOOT_COMPLETED ||
      action == Intent.ACTION_MY_PACKAGE_REPLACED
    ) {
      val appCtx = context.applicationContext
      if (SakuraClanService.isUserStopped(appCtx)) {
        Log.i("SakuraClan", "Boot/update ($action): skipped start because user explicitly stopped service")
        return
      }
      Log.i("SakuraClan", "Boot/update ($action): starting SakuraClanService")
      SakuraClanService.start(appCtx)
    }
  }
}
