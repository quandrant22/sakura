package ru.sakura.mobile.wear

import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.wear.watchface.complications.data.ComplicationData
import androidx.wear.watchface.complications.data.ComplicationType
import androidx.wear.watchface.complications.data.PlainComplicationText
import androidx.wear.watchface.complications.data.ShortTextComplicationData
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceService
import androidx.wear.watchface.complications.datasource.ComplicationDataSourceUpdateRequester
import androidx.wear.watchface.complications.datasource.ComplicationRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

enum class SakuraComplicationSlot {
  PC,
  PHONE,
  VPS,
  STATUS,
}

open class BaseSakuraComplicationService(
  private val fixedSlot: SakuraComplicationSlot? = null
) : ComplicationDataSourceService() {
  private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

  override fun getPreviewData(type: ComplicationType): ComplicationData {
    val preview = when (fixedSlot) {
      SakuraComplicationSlot.PC -> "PC ON"
      SakuraComplicationSlot.PHONE -> "A34 ON"
      SakuraComplicationSlot.VPS -> "VPS ON"
      else -> "SAKURA · ONLINE"
    }
    return shortData(preview, "Sakura")
  }

  override fun onComplicationRequest(
    request: ComplicationRequest,
    listener: ComplicationRequestListener
  ) {
    val prefs = getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
    val slot = fixedSlot ?: when (request.complicationInstanceId) {
      0 -> SakuraComplicationSlot.PC
      1 -> SakuraComplicationSlot.PHONE
      2 -> SakuraComplicationSlot.VPS
      else -> SakuraComplicationSlot.STATUS
    }
    val text = when (slot) {
      SakuraComplicationSlot.PC -> prefs.getString("pc_complication", null)
        ?.takeIf { it.isNotBlank() }
        ?: ("PC " + (prefs.getString("pc", "--")?.takeIf { it.isNotBlank() } ?: "--"))
      SakuraComplicationSlot.PHONE -> "A34 " + (prefs.getString("phone", "--")?.takeIf { it.isNotBlank() } ?: "--")
      SakuraComplicationSlot.VPS -> "VPS " + (prefs.getString("vps", "--")?.takeIf { it.isNotBlank() } ?: "--")
      SakuraComplicationSlot.STATUS -> prefs.getString("status", "SAKURA · STANDBY")
        ?.takeIf { it.isNotBlank() }
        ?: "SAKURA · STANDBY"
    }
    Log.d(
      "SakuraWatch",
      "Complication request (${javaClass.simpleName}) instance=${request.complicationInstanceId} -> '$text'"
    )
    val tapIntent = Intent(this, MainActivity::class.java).apply {
      putExtra(MainActivity.EXTRA_AUTO_LISTEN, true)
    }
    val tap = PendingIntent.getActivity(
      this,
      request.complicationInstanceId + (fixedSlot?.ordinal ?: 0) * 100,
      tapIntent,
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
    )
    listener.onComplicationData(shortData(text, "Sakura", tap))
  }

  private fun shortData(
    text: String,
    title: String,
    tap: PendingIntent? = null
  ): ComplicationData =
    ShortTextComplicationData.Builder(
      PlainComplicationText.Builder(text).build(),
      PlainComplicationText.Builder(title).build()
    ).apply {
      if (tap != null) setTapAction(tap)
    }.build()

  override fun onComplicationActivated(
    complicationInstanceId: Int,
    type: ComplicationType
  ) {
    Log.i("SakuraWatch", "Complication activated (${javaClass.simpleName}) instance=$complicationInstanceId")
    SakuraPinchSensorService.sync(applicationContext)
    scope.launch {
      SakuraWearListenerService.hydrateFromDataLayerAndSync(applicationContext)
    }
  }

  override fun onComplicationDeactivated(complicationInstanceId: Int) = Unit

  override fun onDestroy() {
    scope.cancel()
    super.onDestroy()
  }

  companion object {
    fun requestUpdateAllProviders(context: Context) {
      val providers = listOf(
        SakuraComplicationDataSourceService::class.java,
        SakuraPcComplicationService::class.java,
        SakuraPhoneComplicationService::class.java,
        SakuraVpsComplicationService::class.java,
      )
      for (cls in providers) {
        try {
          ComplicationDataSourceUpdateRequester.create(
            context,
            ComponentName(context, cls)
          ).requestUpdateAll()
        } catch (_: Exception) {}
      }
    }
  }
}

class SakuraComplicationDataSourceService : BaseSakuraComplicationService(null)
class SakuraPcComplicationService : BaseSakuraComplicationService(SakuraComplicationSlot.PC)
class SakuraPhoneComplicationService : BaseSakuraComplicationService(SakuraComplicationSlot.PHONE)
class SakuraVpsComplicationService : BaseSakuraComplicationService(SakuraComplicationSlot.VPS)
