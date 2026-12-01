package ru.sakura.mobile.wear

import android.nfc.cardemulation.HostApduService
import android.os.Bundle
import android.util.Log
import org.json.JSONObject

/**
 * Custom HCE service for Watch <-> Galaxy A34 quick tap without interfering with Mir Pay.
 * Registered under android:category="other" in apduservice.xml.
 */
class SakuraHceService : HostApduService() {
  override fun processCommandApdu(commandApdu: ByteArray?, extras: Bundle?): ByteArray {
    if (commandApdu == null || commandApdu.size < 4) {
      return SW_WRONG_LENGTH
    }
    val cla = commandApdu[0].toInt() and 0xFF
    val ins = commandApdu[1].toInt() and 0xFF
    if (cla == 0x00 && ins == 0xA4) {
      val json = JSONObject()
        .put("app", "sakura")
        .put("node", "watch4")
        .put("ts", System.currentTimeMillis())
        .toString()
      Log.i("SakuraNFC", "HCE SELECT AID handled: $json")
      return json.toByteArray(Charsets.UTF_8) + SW_OK
    }
    return SW_INS_NOT_SUPPORTED
  }

  override fun onDeactivated(reason: Int) {
    Log.d("SakuraNFC", "HCE deactivated reason=$reason")
  }

  companion object {
    private val SW_OK = byteArrayOf(0x90.toByte(), 0x00.toByte())
    private val SW_INS_NOT_SUPPORTED = byteArrayOf(0x6D.toByte(), 0x00.toByte())
    private val SW_WRONG_LENGTH = byteArrayOf(0x67.toByte(), 0x00.toByte())
  }
}
