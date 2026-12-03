package ru.sakura.mobile.wear

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.content.ContextCompat

/**
 * Foreground service keeping SakuraLink Bluetooth RFCOMM connection alive between Watch 4 and A34.
 */
class SakuraLinkService : Service() {

  @Volatile
  private var running = false
  private var workerThread: Thread? = null
  private val sleepLock = Object()
  private var receiverRegistered = false

  private val btReceiver = object : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
      when (intent.action) {
        BluetoothAdapter.ACTION_STATE_CHANGED,
        BluetoothDevice.ACTION_ACL_CONNECTED -> wakeWorker()
      }
    }
  }

  override fun onCreate() {
    super.onCreate()
    SakuraLinkClient.hydrateFromPrefs(applicationContext)
    ensureChannel()
    startForegroundCompat()

    val filter = IntentFilter().apply {
      addAction(BluetoothAdapter.ACTION_STATE_CHANGED)
      addAction(BluetoothDevice.ACTION_ACL_CONNECTED)
    }
    ContextCompat.registerReceiver(this, btReceiver, filter, ContextCompat.RECEIVER_EXPORTED)
    receiverRegistered = true

    SakuraLinkClient.setReconnectWakeup { wakeWorker() }
    startWorker()
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    startForegroundCompat()
    if (intent?.action == ACTION_RECONNECT) {
      wakeWorker()
    }
    if (!running) startWorker()
    return START_STICKY
  }

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onDestroy() {
    running = false
    SakuraLinkClient.setReconnectWakeup(null)
    wakeWorker()
    workerThread?.interrupt()
    workerThread = null
    if (receiverRegistered) {
      try {
        unregisterReceiver(btReceiver)
      } catch (_: Exception) {}
      receiverRegistered = false
    }
    super.onDestroy()
  }

  private fun wakeWorker() {
    synchronized(sleepLock) {
      sleepLock.notifyAll()
    }
  }

  private fun startWorker() {
    if (running) return
    running = true
    val t = Thread({
      SakuraLinkClient.connectAndPump(
        context = applicationContext,
        shouldKeepRunning = { running },
        onSleepWait = { ms ->
          synchronized(sleepLock) {
            try {
              sleepLock.wait(ms)
            } catch (_: InterruptedException) {}
          }
        }
      )
    }, "SakuraLinkClientThread")
    t.isDaemon = true
    workerThread = t
    t.start()
  }

  private fun ensureChannel() {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
    val nm = getSystemService(NotificationManager::class.java) ?: return
    if (nm.getNotificationChannel(CHANNEL_ID) == null) {
      nm.createNotificationChannel(
        NotificationChannel(
          CHANNEL_ID,
          "SakuraLink Bluetooth",
          NotificationManager.IMPORTANCE_MIN
        ).apply {
          description = "Direct RFCOMM link to Galaxy A34 without Wi-Fi"
          setShowBadge(false)
          setSound(null, null)
          enableVibration(false)
        }
      )
    }
  }

  private fun startForegroundCompat() {
    val pi = PendingIntent.getActivity(
      this,
      4430,
      Intent(this, SakuraHomeActivity::class.java),
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    val notif = Notification.Builder(this, CHANNEL_ID)
      .setSmallIcon(R.drawable.ic_sakura_launcher)
      .setContentTitle("SakuraLink")
      .setContentText("Bluetooth RFCOMM link active")
      .setOngoing(true)
      .setShowWhen(false)
      .setContentIntent(pi)
      .build()
    try {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
        startForeground(NOTIFICATION_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
      } else {
        startForeground(NOTIFICATION_ID, notif)
      }
    } catch (e: Exception) {
      Log.w("SakuraLink", "Foreground promotion skipped: ${e.message}")
    }
  }

  companion object {
    private const val CHANNEL_ID = "sakura_link_rfcomm_v1"
    private const val NOTIFICATION_ID = 4430
    const val ACTION_RECONNECT = "ru.sakura.mobile.wear.LINK_RECONNECT"

    fun start(context: Context) {
      val intent = Intent(context, SakuraLinkService::class.java)
      try {
        ContextCompat.startForegroundService(context, intent)
      } catch (_: Exception) {
        try {
          context.startService(intent)
        } catch (_: Exception) {}
      }
    }
  }
}
