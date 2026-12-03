package expo.modules.sakurawake

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat

/**
 * Lightweight background foreground service keeping A34's Sakura WebSocket
 * and direct SakuraLink Bluetooth RFCOMM server alive when the screen is off.
 */
class SakuraClanService : Service() {
  override fun onCreate() {
    super.onCreate()
    ensureChannel()
    ensureForeground()
    SakuraLinkServer.start(applicationContext)
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    if (intent?.action == ACTION_STOP) {
      SakuraLinkServer.stop()
      try {
        stopForeground(STOP_FOREGROUND_REMOVE)
      } catch (_: Exception) {}
      stopSelf()
      return START_NOT_STICKY
    }
    ensureForeground()
    SakuraLinkServer.start(applicationContext)
    return START_STICKY
  }

  override fun onDestroy() {
    SakuraLinkServer.stop()
    super.onDestroy()
  }

  override fun onBind(intent: Intent?): IBinder? = null

  private fun ensureChannel() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (nm.getNotificationChannel(CHANNEL_ID) == null) {
      nm.createNotificationChannel(
        NotificationChannel(
          CHANNEL_ID,
          "Связь с кланом и часами",
          NotificationManager.IMPORTANCE_MIN
        ).apply {
          description = "Поддерживает прямой Bluetooth-канал SakuraLink с Galaxy Watch 4"
          setShowBadge(false)
          enableVibration(false)
          setSound(null, null)
        }
      )
    }
  }

  private fun ensureForeground() {
    val openIntent = Intent(Intent.ACTION_VIEW, Uri.parse("sakura:///(tabs)")).apply {
      setPackage(packageName)
      addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
    }
    val pi = PendingIntent.getActivity(
      this,
      4410,
      openIntent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    val notif = NotificationCompat.Builder(this, CHANNEL_ID)
      .setSmallIcon(R.drawable.ic_sakura_notif)
      .setContentTitle("SakuraLink Core")
      .setContentText("Прямой Bluetooth-канал с часами и кланом активен")
      .setPriority(NotificationCompat.PRIORITY_MIN)
      .setOngoing(true)
      .setSilent(true)
      .setShowWhen(false)
      .setContentIntent(pi)
      .build()

    try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
        startForeground(
          NOTIFICATION_ID,
          notif,
          ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC or ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
        )
      } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
        startForeground(
          NOTIFICATION_ID,
          notif,
          ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
        )
      } else {
        startForeground(NOTIFICATION_ID, notif)
      }
    } catch (_: Exception) {
      try {
        startForeground(NOTIFICATION_ID, notif)
      } catch (_: Exception) {}
    }
  }

  companion object {
    private const val CHANNEL_ID = "sakura_clan_bg_v1"
    private const val NOTIFICATION_ID = 4402
    const val ACTION_STOP = "expo.modules.sakurawake.CLAN_STOP"

    fun start(context: Context) {
      val intent = Intent(context, SakuraClanService::class.java)
      try {
        ContextCompat.startForegroundService(context, intent)
      } catch (_: Exception) {
        try {
          context.startService(intent)
        } catch (_: Exception) {}
      }
    }

    fun stop(context: Context) {
      try {
        context.stopService(Intent(context, SakuraClanService::class.java))
      } catch (_: Exception) {}
    }
  }
}
