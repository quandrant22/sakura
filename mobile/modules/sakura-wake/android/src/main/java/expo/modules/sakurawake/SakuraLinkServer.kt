package expo.modules.sakurawake

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothServerSocket
import android.bluetooth.BluetoothSocket
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.os.Build
import android.util.Log
import androidx.core.content.ContextCompat
import org.json.JSONObject
import java.io.BufferedReader
import java.io.BufferedWriter
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.util.UUID

/**
 * Direct Bluetooth RFCOMM Server ("SakuraLink") running inside SakuraClanService on Galaxy A34.
 * Replaces Google Wear OS Data Layer with direct Wi-Fi-independent socket communication.
 */
object SakuraLinkServer {
  val SAKURA_LINK_UUID: UUID = UUID.fromString("f8b4c9e0-7a1d-4e2b-9c3f-5a6b7c8d9e0f")
  private const val SERVICE_NAME = "SakuraLink"
  private const val TAG = "SakuraLink"

  @Volatile
  private var running = false
  private var acceptThread: Thread? = null
  private var keepAliveThread: Thread? = null

  private val writeLock = Any()
  @Volatile
  private var serverSocket: BluetoothServerSocket? = null
  @Volatile
  private var clientSocket: BluetoothSocket? = null
  @Volatile
  private var clientWriter: BufferedWriter? = null

  @Volatile
  var isWatchConnected: Boolean = false
    private set

  fun hasBluetoothPermission(context: Context): Boolean {
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
      return ContextCompat.checkSelfPermission(context, Manifest.permission.BLUETOOTH_CONNECT) ==
        PackageManager.PERMISSION_GRANTED
    }
    return true
  }

  fun isHeadphonesConnected(context: Context): Boolean {
    val am = context.getSystemService(AudioManager::class.java) ?: return false
    val devices = am.getDevices(AudioManager.GET_DEVICES_OUTPUTS)
    return devices.any { dev ->
      when (dev.type) {
        AudioDeviceInfo.TYPE_WIRED_HEADSET,
        AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
        AudioDeviceInfo.TYPE_BLUETOOTH_A2DP,
        AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
        AudioDeviceInfo.TYPE_USB_HEADSET,
        AudioDeviceInfo.TYPE_BLE_HEADSET -> true
        else -> false
      }
    }
  }

  fun start(context: Context) {
    val appCtx = context.applicationContext
    if (running) return
    running = true

    acceptThread = Thread({
      acceptLoop(appCtx)
    }, "SakuraLinkAccept").apply {
      isDaemon = true
      start()
    }

    keepAliveThread = Thread({
      keepAliveLoop(appCtx)
    }, "SakuraLinkKeepAlive").apply {
      isDaemon = true
      start()
    }
  }

  fun stop() {
    running = false
    try {
      serverSocket?.close()
    } catch (_: Exception) {}
    serverSocket = null
    closeClient()
    acceptThread?.interrupt()
    acceptThread = null
    keepAliveThread?.interrupt()
    keepAliveThread = null
  }

  private fun closeClient() {
    synchronized(writeLock) {
      try {
        clientWriter?.close()
      } catch (_: Exception) {}
      try {
        clientSocket?.close()
      } catch (_: Exception) {}
      clientWriter = null
      clientSocket = null
      isWatchConnected = false
    }
  }

  @SuppressLint("MissingPermission")
  private fun acceptLoop(context: Context) {
    while (running) {
      if (!hasBluetoothPermission(context)) {
        try {
          Thread.sleep(3000L)
        } catch (_: InterruptedException) {
          break
        }
        continue
      }

      val mgr = context.getSystemService(BluetoothManager::class.java)
      val adapter: BluetoothAdapter? = mgr?.adapter
      if (adapter == null || !adapter.isEnabled) {
        try {
          Thread.sleep(3000L)
        } catch (_: InterruptedException) {
          break
        }
        continue
      }

      try {
        val srv = adapter.listenUsingInsecureRfcommWithServiceRecord(SERVICE_NAME, SAKURA_LINK_UUID)
        serverSocket = srv
        Log.i(TAG, "RFCOMM Server listening on UUID=$SAKURA_LINK_UUID")

        while (running && adapter.isEnabled) {
          val sock = srv.accept() ?: break
          handleClientSocket(context, sock)
        }
      } catch (e: Exception) {
        if (running) {
          Log.w(TAG, "RFCOMM accept loop error: ${e.message}")
        }
      } finally {
        try {
          serverSocket?.close()
        } catch (_: Exception) {}
        serverSocket = null
      }

      if (running) {
        try {
          Thread.sleep(2000L)
        } catch (_: InterruptedException) {
          break
        }
      }
    }
  }

  @SuppressLint("MissingPermission")
  private fun handleClientSocket(context: Context, sock: BluetoothSocket) {
    closeClient()
    synchronized(writeLock) {
      clientSocket = sock
      clientWriter = BufferedWriter(OutputStreamWriter(sock.outputStream, Charsets.UTF_8))
      isWatchConnected = true
    }
    Log.i(TAG, "Watch connected via SakuraLink RFCOMM: ${sock.remoteDevice?.name} (${sock.remoteDevice?.address})")

    // Immediately send cached clan telemetry snapshot on connect
    val cached = SakuraWatchBridge.getCachedTelemetry(context)
    if (!cached.isNullOrBlank()) {
      sendTelemetryJson(cached)
    }

    try {
      val reader = BufferedReader(InputStreamReader(sock.inputStream, Charsets.UTF_8))
      while (running) {
        val line = reader.readLine() ?: break
        if (line.isBlank()) continue
        handleIncomingFromWatch(context, line)
      }
    } catch (e: Exception) {
      Log.w(TAG, "RFCOMM client disconnected: ${e.message}")
    } finally {
      synchronized(writeLock) {
        if (clientSocket === sock) {
          clientWriter = null
          clientSocket = null
          isWatchConnected = false
        }
      }
      try {
        sock.close()
      } catch (_: Exception) {}
    }
  }

  private fun handleIncomingFromWatch(context: Context, line: String) {
    try {
      val obj = JSONObject(line)
      when (obj.optString("type")) {
        "pong" -> Unit
        "ping" -> sendJson(JSONObject().put("type", "pong").put("ts", System.currentTimeMillis()).toString())
        "watch_health" -> SakuraWatchBridge.emitTelemetry(line)
        "sync" -> {
          val cached = SakuraWatchBridge.getCachedTelemetry(context)
          if (!cached.isNullOrBlank()) {
            sendTelemetryJson(cached)
          }
          SakuraWatchBridge.handleIncomingRequest(context, line)
        }
        else -> {
          Log.i(TAG, "Incoming RFCOMM watch message type=${obj.optString("type")}")
          SakuraWatchBridge.handleIncomingRequest(context, line)
        }
      }
    } catch (e: Exception) {
      Log.w(TAG, "Invalid JSON line from Watch: ${e.message}")
    }
  }

  private fun keepAliveLoop(context: Context) {
    while (running) {
      try {
        Thread.sleep(15_000L)
      } catch (_: InterruptedException) {
        break
      }
      if (!isWatchConnected) continue
      val cached = SakuraWatchBridge.getCachedTelemetry(context)
      if (!cached.isNullOrBlank()) {
        sendTelemetryJson(cached)
      } else {
        sendJson(JSONObject().put("type", "ping").put("ts", System.currentTimeMillis()).toString())
      }
    }
  }

  fun sendTelemetryJson(telemetryJson: String): Boolean {
    return try {
      val envelope = JSONObject()
        .put("type", "telemetry")
        .put("payload", JSONObject(telemetryJson))
        .put("ts", System.currentTimeMillis())
        .toString()
      sendJson(envelope)
    } catch (_: Exception) {
      false
    }
  }

  fun sendReply(text: String, state: String = "speaking"): Boolean {
    val payload = JSONObject()
      .put("type", "reply")
      .put("text", text)
      .put("state", state)
      .put("ts", System.currentTimeMillis())
      .toString()
    return sendJson(payload)
  }

  fun sendState(state: String): Boolean {
    val payload = JSONObject()
      .put("type", "state")
      .put("state", state)
      .put("ts", System.currentTimeMillis())
      .toString()
    return sendJson(payload)
  }

  fun sendJson(json: String): Boolean {
    synchronized(writeLock) {
      val w = clientWriter ?: return false
      return try {
        w.write(json)
        w.write("\n")
        w.flush()
        true
      } catch (e: Exception) {
        Log.w(TAG, "RFCOMM write error: ${e.message}")
        try {
          clientSocket?.close()
        } catch (_: Exception) {}
        clientWriter = null
        clientSocket = null
        isWatchConnected = false
        false
      }
    }
  }
}
