package ru.sakura.mobile.wear

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.SystemClock
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.res.ResourcesCompat
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Pure non-focusable HUD overlay rendered over SakuraGlSurfaceView.
 * Uses Orbitron for all Latin/numeric metrics and system Sans-Serif for Cyrillic replies.
 * Bottom mic pill stays compact (well within the 450x450 circular bezel) and clearly
 * displays both routing mode (AUTO vs fixed MIC) and exact active device (WATCH / PC / A34).
 */
class SakuraHudOverlay(context: Context) : FrameLayout(context) {

  private val orbitronRegular: Typeface =
    ResourcesCompat.getFont(context, R.font.orbitron_regular) ?: Typeface.MONOSPACE
  private val orbitronMedium: Typeface =
    ResourcesCompat.getFont(context, R.font.orbitron_medium) ?: Typeface.MONOSPACE

  private val timeFormat = SimpleDateFormat("HH:mm", Locale.US)
  private val secFormat = SimpleDateFormat("ss", Locale.US)
  private val dateFormat = SimpleDateFormat("EEE dd", Locale.US)

  private val topBox: LinearLayout
  private val tvTime: TextView
  private val tvSec: TextView
  private val tvDate: TextView

  private val leftWing: LinearLayout
  private val tvBat: TextView
  private val tvHr: TextView
  private val tvSteps: TextView

  private val rightWing: LinearLayout
  private val tvPc: TextView
  private val tvMt: TextView
  private val rowMt: LinearLayout
  private val tvPhone: TextView
  private val tvVps: TextView

  private val bottomBox: LinearLayout
  private val replyCard: LinearLayout
  private val replyCardBg: GradientDrawable
  private val tvReply: TextView
  private val statusRow: LinearLayout
  private val statusDot: View
  private val tvState: TextView
  private val micPill: LinearLayout
  private val micPillBg: GradientDrawable
  private val ivMic: ImageView
  private val tvMic: TextView

  private var lastLayoutW = 0

  init {
    isFocusable = false
    isFocusableInTouchMode = false
    isClickable = false

    // Top 12 o'clock: HH:mm ss + EEE dd
    topBox = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.CENTER_HORIZONTAL
      isFocusable = false
    }
    val clockRow = LinearLayout(context).apply {
      orientation = LinearLayout.HORIZONTAL
      gravity = Gravity.CENTER_HORIZONTAL or Gravity.BOTTOM
      isFocusable = false
    }
    tvTime = makeOrbitronText(27f, Color.parseColor("#FFF5FA"), medium = true)
    tvSec = makeOrbitronText(9.5f, Color.parseColor("#D8FF85B8"), medium = false).apply {
      setPadding(dp(3), 0, 0, dp(3))
    }
    clockRow.addView(tvTime)
    clockRow.addView(tvSec)
    tvDate = makeOrbitronText(8.5f, Color.parseColor("#B5FF9FD0"), medium = false).apply {
      gravity = Gravity.CENTER
      letterSpacing = 0.12f
    }
    topBox.addView(clockRow, LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
      gravity = Gravity.CENTER_HORIZONTAL
    })
    topBox.addView(tvDate, LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
      gravity = Gravity.CENTER_HORIZONTAL
    })
    addView(topBox, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.TOP or Gravity.CENTER_HORIZONTAL))

    // Left 9 o'clock: Watch sensors (BAT, HR, STEP)
    leftWing = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.START
      isFocusable = false
    }
    val (batRow, batText) = makeLeftStatRow(R.drawable.ic_hud_bat, "#FFD6E8")
    val (hrRow, hrText) = makeLeftStatRow(R.drawable.ic_hud_hr, "#FFD6E8")
    val (stepRow, stepText) = makeLeftStatRow(R.drawable.ic_hud_steps, "#FFD6E8")
    tvBat = batText
    tvHr = hrText
    tvSteps = stepText
    leftWing.addView(batRow)
    leftWing.addView(hrRow)
    leftWing.addView(stepRow)
    addView(leftWing, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.START or Gravity.CENTER_VERTICAL))

    // Right 3 o'clock: Clan status (PC, MT, A34, VPS)
    rightWing = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.END
      isFocusable = false
    }
    val (pcRow, pcText) = makeRightStatRow(R.drawable.ic_hud_pc, "#72EFFF")
    val (mtRow, mtText) = makeRightStatRow(R.drawable.ic_hud_pc, "#8CFFCB")
    val (phoneRow, phoneText) = makeRightStatRow(R.drawable.ic_hud_phone, "#FFF4FA")
    val (vpsRow, vpsText) = makeRightStatRow(R.drawable.ic_hud_vps, "#C584FF")
    tvPc = pcText
    rowMt = mtRow
    tvMt = mtText
    rowMt.visibility = GONE
    tvPhone = phoneText
    tvVps = vpsText
    rightWing.addView(pcRow)
    rightWing.addView(mtRow)
    rightWing.addView(phoneRow)
    rightWing.addView(vpsRow)
    addView(rightWing, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.END or Gravity.CENTER_VERTICAL))

    // Bottom 6 o'clock: Cyrillic reply/hint card + compact status line + dedicated Mic pill
    bottomBox = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.CENTER_HORIZONTAL
      isFocusable = false
    }

    replyCardBg = GradientDrawable().apply {
      setColor(Color.parseColor("#CC0D0714"))
      setStroke(dp(1), Color.parseColor("#55FF85B8"))
      cornerRadius = dpF(11f)
    }
    replyCard = LinearLayout(context).apply {
      orientation = LinearLayout.VERTICAL
      gravity = Gravity.CENTER
      background = replyCardBg
      setPadding(dp(10), dp(4), dp(10), dp(4))
      visibility = GONE
      isFocusable = false
    }
    tvReply = TextView(context).apply {
      typeface = Typeface.SANS_SERIF
      setTextColor(Color.parseColor("#FFF4FA"))
      setTextSize(TypedValue.COMPLEX_UNIT_SP, 10.5f)
      gravity = Gravity.CENTER
      maxLines = 3
      ellipsize = TextUtils.TruncateAt.END
      isFocusable = false
    }
    replyCard.addView(tvReply)

    statusRow = LinearLayout(context).apply {
      orientation = LinearLayout.HORIZONTAL
      gravity = Gravity.CENTER
      isFocusable = false
    }
    statusDot = View(context).apply {
      background = GradientDrawable().apply {
        shape = GradientDrawable.OVAL
        setColor(Color.parseColor("#FF85B8"))
      }
      isFocusable = false
    }
    tvState = makeOrbitronText(6.8f, Color.parseColor("#CCF5E8F0"), medium = false).apply {
      letterSpacing = 0.08f
      maxLines = 1
    }
    val dotSize = dp(5)
    statusRow.addView(statusDot, LinearLayout.LayoutParams(dotSize, dotSize).apply {
      marginEnd = dp(4)
    })
    statusRow.addView(tvState)

    micPillBg = GradientDrawable().apply {
      setColor(Color.parseColor("#C40B0612"))
      setStroke(dp(1), Color.parseColor("#66FF85B8"))
      cornerRadius = dpF(99f)
    }
    micPill = LinearLayout(context).apply {
      orientation = LinearLayout.HORIZONTAL
      gravity = Gravity.CENTER
      background = micPillBg
      setPadding(dp(11), dp(4), dp(11), dp(4))
      isFocusable = false
    }
    ivMic = ImageView(context).apply {
      setImageResource(R.drawable.ic_hud_mic)
      isFocusable = false
    }
    tvMic = makeOrbitronText(7.8f, Color.parseColor("#FFF5FA"), medium = true).apply {
      letterSpacing = 0.06f
      maxLines = 1
    }
    micPill.addView(ivMic, LinearLayout.LayoutParams(dp(10), dp(10)).apply {
      marginEnd = dp(5)
    })
    micPill.addView(tvMic)

    bottomBox.addView(replyCard, LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
      bottomMargin = dp(4)
      gravity = Gravity.CENTER_HORIZONTAL
    })
    bottomBox.addView(statusRow, LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
      bottomMargin = dp(4)
      gravity = Gravity.CENTER_HORIZONTAL
    })
    bottomBox.addView(micPill, LinearLayout.LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT).apply {
      gravity = Gravity.CENTER_HORIZONTAL
    })
    addView(bottomBox, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL))
  }

  override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
    super.onSizeChanged(w, h, oldw, oldh)
    if (w <= 0 || w == lastLayoutW) return
    lastLayoutW = w
    val scale = w / 450f
    val sideInset = maxOf(48, (48f * scale).toInt())
    val topMargin = (24f * scale).toInt()
    val bottomMargin = (28f * scale).toInt()

    (topBox.layoutParams as LayoutParams).topMargin = topMargin
    (leftWing.layoutParams as LayoutParams).marginStart = sideInset
    (rightWing.layoutParams as LayoutParams).marginEnd = sideInset
    (bottomBox.layoutParams as LayoutParams).apply {
      this.bottomMargin = bottomMargin
      marginStart = (58f * scale).toInt()
      marginEnd = (58f * scale).toInt()
    }
    tvReply.maxWidth = (w * 0.56f).toInt()
  }

  fun updateClock(nowMs: Long = System.currentTimeMillis()) {
    val date = Date(nowMs)
    tvTime.text = timeFormat.format(date)
    tvSec.text = secFormat.format(date)
    tvDate.text = dateFormat.format(date).uppercase(Locale.US)
  }

  fun render(
    coreState: CoreState,
    telemetry: ClanTelemetry,
    micMode: MicRouteMode,
    replyText: String,
    activeMicTarget: String?,
    isAmbient: Boolean
  ) {
    updateClock()

    if (isAmbient || coreState == CoreState.AOD) {
      tvTime.setTextColor(Color.parseColor("#99FFAFD4"))
      tvSec.visibility = GONE
      tvDate.visibility = GONE
      leftWing.visibility = GONE
      rightWing.visibility = GONE
      replyCard.visibility = GONE
      statusRow.visibility = GONE
      micPill.visibility = GONE
      return
    }

    tvTime.setTextColor(Color.parseColor("#FFF5FA"))
    tvSec.visibility = VISIBLE
    tvDate.visibility = VISIBLE
    leftWing.visibility = VISIBLE
    rightWing.visibility = VISIBLE
    statusRow.visibility = VISIBLE
    micPill.visibility = VISIBLE

    // Left sensors
    tvBat.text = telemetry.watchBattery?.let { "BAT $it%" } ?: "BAT --"
    tvHr.text = telemetry.heartRate?.let { "HR $it" } ?: "HR --"
    tvSteps.text = telemetry.stepsToday?.let { steps ->
      if (steps >= 1000) String.format(Locale.US, "STEP %.1fK", steps / 1000f)
      else "STEP $steps"
    } ?: "STEP --"

    // Right clan telemetry
    tvPc.text = when {
      telemetry.pcOnline && telemetry.pcCpu != null -> "PC ${telemetry.pcCpu}%"
      telemetry.pcOnline -> "PC ON"
      else -> "PC OFF"
    }
    if (telemetry.mostechOnline) {
      rowMt.visibility = VISIBLE
      tvMt.text = telemetry.mostechCpu?.let { "MT $it%" } ?: "MT ON"
    } else {
      rowMt.visibility = GONE
    }
    tvPhone.text = when {
      telemetry.phoneOnline && telemetry.phoneBattery != null -> "A34 ${telemetry.phoneBattery}%"
      telemetry.phoneOnline -> "A34 ON"
      telemetry.btConnected -> "A34 BT"
      else -> "A34 OFF"
    }
    tvVps.text = when {
      telemetry.vpsOnline && telemetry.ping != null -> "VPS ${telemetry.ping}MS"
      telemetry.vpsOnline -> "VPS ON"
      else -> "VPS OFF"
    }

    val nowElapsed = SystemClock.elapsedRealtime()
    val isListening = coreState == CoreState.LISTENING
    val resolvedMic = activeMicTarget?.takeIf { isListening }
      ?: telemetry.resolveEffectiveMic(micMode, nowElapsed)

    // Bottom reply or clear active mic guidance
    val hintOrReply = when {
      replyText.isNotBlank() -> replyText.trim().take(120)
      isListening -> when (resolvedMic) {
        "pc" -> "Слушает микрофон ПК…"
        "phone" -> "Слушает телефон A34…"
        else -> "Говори в часы…"
      }
      coreState == CoreState.THINKING -> "Сакура думает…"
      else -> ""
    }
    if (hintOrReply.isNotBlank()) {
      tvReply.text = hintOrReply
      if (coreState == CoreState.ALERT) {
        replyCardBg.setColor(Color.parseColor("#E6240912"))
        replyCardBg.setStroke(dp(1), Color.parseColor("#CCFF5C7A"))
        tvReply.setTextColor(Color.parseColor("#FFDCE4"))
      } else {
        replyCardBg.setColor(Color.parseColor("#CC0D0714"))
        replyCardBg.setStroke(dp(1), Color.parseColor("#55FF85B8"))
        tvReply.setTextColor(Color.parseColor("#FFF4FA"))
      }
      replyCard.visibility = VISIBLE
    } else {
      replyCard.visibility = GONE
    }

    // Compact status line above mic pill
    val effectiveState = if (coreState == CoreState.IDLE && !telemetry.btConnected && !telemetry.vpsOnline) {
      CoreState.WAITING
    } else {
      coreState
    }
    tvState.text = when (effectiveState) {
      CoreState.WAITING -> "BT LINK"
      CoreState.IDLE -> if (telemetry.vpsOnline) "ONLINE" else "LOCAL"
      CoreState.LISTENING -> "LISTENING"
      CoreState.THINKING -> "THINKING"
      CoreState.SPEAKING -> "SPEAKING"
      CoreState.ALERT -> "ALERT"
      CoreState.AOD -> "SLEEP"
    }

    val dotColor = when (effectiveState) {
      CoreState.LISTENING -> Color.parseColor("#72EFFF")
      CoreState.THINKING -> Color.parseColor("#C584FF")
      CoreState.SPEAKING -> Color.parseColor("#FF85B8")
      CoreState.ALERT -> Color.parseColor("#FF5C7A")
      CoreState.WAITING -> Color.parseColor("#7A6E88")
      else -> Color.parseColor("#FF64A4")
    }
    (statusDot.background as? GradientDrawable)?.setColor(dotColor)

    // Dedicated compact Mic pill (never overflows round bezel)
    tvMic.text = telemetry.formatMicPill(
      mode = micMode,
      isListening = isListening,
      activeTarget = if (isListening) resolvedMic else null,
      nowElapsedMs = nowElapsed
    )
    val micColor = when (resolvedMic) {
      "pc" -> Color.parseColor("#72EFFF")
      "phone" -> Color.parseColor("#FFD27D")
      else -> Color.parseColor("#FF85B8")
    }
    val borderAlpha = if (isListening) 0xCC else 0x66
    val strokeColor = (borderAlpha shl 24) or (micColor and 0x00FFFFFF)
    micPillBg.setStroke(dp(1), strokeColor)
    micPillBg.setColor(if (isListening) Color.parseColor("#E0111926") else Color.parseColor("#C40B0612"))
    ivMic.imageTintList = ColorStateList.valueOf(micColor)
    tvMic.setTextColor(if (isListening) micColor else Color.parseColor("#FFF5FA"))
  }

  private fun makeOrbitronText(sp: Float, color: Int, medium: Boolean): TextView =
    TextView(context).apply {
      typeface = if (medium) orbitronMedium else orbitronRegular
      setTextColor(color)
      setTextSize(TypedValue.COMPLEX_UNIT_SP, sp)
      includeFontPadding = false
      isFocusable = false
    }

  private fun makeLeftStatRow(iconRes: Int, colorHex: String): Pair<LinearLayout, TextView> {
    val row = LinearLayout(context).apply {
      orientation = LinearLayout.HORIZONTAL
      gravity = Gravity.CENTER_VERTICAL
      setPadding(0, dp(3), 0, dp(3))
      isFocusable = false
    }
    val icon = ImageView(context).apply {
      setImageResource(iconRes)
      isFocusable = false
    }
    val label = makeOrbitronText(7.5f, Color.parseColor(colorHex), medium = true).apply {
      setPadding(dp(3), 0, 0, 0)
    }
    row.addView(icon, LinearLayout.LayoutParams(dp(9), dp(9)))
    row.addView(label)
    return row to label
  }

  private fun makeRightStatRow(iconRes: Int, colorHex: String): Pair<LinearLayout, TextView> {
    val row = LinearLayout(context).apply {
      orientation = LinearLayout.HORIZONTAL
      gravity = Gravity.CENTER_VERTICAL or Gravity.END
      setPadding(0, dp(3), 0, dp(3))
      isFocusable = false
    }
    val label = makeOrbitronText(7.5f, Color.parseColor(colorHex), medium = true).apply {
      gravity = Gravity.END
      setPadding(0, 0, dp(3), 0)
    }
    val icon = ImageView(context).apply {
      setImageResource(iconRes)
      isFocusable = false
    }
    row.addView(label)
    row.addView(icon, LinearLayout.LayoutParams(dp(9), dp(9)))
    return row to label
  }

  private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()
  private fun dpF(v: Float): Float = v * resources.displayMetrics.density
}
