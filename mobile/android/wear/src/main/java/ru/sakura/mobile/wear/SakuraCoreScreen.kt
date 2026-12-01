package ru.sakura.mobile.wear

import android.graphics.drawable.AnimatedImageDrawable
import android.widget.ImageView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val Orbitron = FontFamily(
  Font(R.font.orbitron_regular, FontWeight.Normal),
  Font(R.font.orbitron_medium, FontWeight.Medium)
)

@Composable
fun SakuraCoreScreen(
  state: CoreState,
  audioLevel: Float,
  telemetry: Telemetry,
  reply: String,
  showMirPayShortcut: Boolean = false,
  pinchWakeBadge: String = "PINCH OFF",
  pinchWakeActive: Boolean = false,
  onTapOrb: () -> Unit,
  onTogglePinchWake: () -> Unit = {},
  onOpenMirPay: () -> Unit = {}
) {
  val context = LocalContext.current
  val orbAnimation = remember(context) {
    context.getDrawable(R.drawable.sakura_orb_animated) as? AnimatedImageDrawable
      ?: error("sakura_orb_animated must be an animated WebP drawable")
  }
  val ambientOrb = remember(context) {
    context.getDrawable(R.drawable.sakura_orb_aod)
      ?: error("sakura_orb_aod is missing")
  }
  var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
  val ambient = state == CoreState.AOD

  LaunchedEffect(ambient) {
    while (true) {
      delay(if (ambient) 60_000L else 1_000L)
      now = System.currentTimeMillis()
    }
  }

  DisposableEffect(orbAnimation, ambient) {
    if (ambient) orbAnimation.stop() else orbAnimation.start()
    onDispose { orbAnimation.stop() }
  }

  BoxWithConstraints(
    modifier = Modifier
      .fillMaxSize()
      .background(Color.Black)
  ) {
    // Proportional scale aligned with 450x450 watchface.xml coordinates
    val scale = (maxWidth / 450f).value

    AndroidView(
      factory = { viewContext ->
        ImageView(viewContext).apply {
          scaleType = ImageView.ScaleType.FIT_CENTER
          isClickable = false
          isFocusable = false
          setLayerType(ImageView.LAYER_TYPE_HARDWARE, null)
        }
      },
      update = { imageView ->
        val drawable = if (ambient) ambientOrb else orbAnimation
        if (imageView.drawable !== drawable) imageView.setImageDrawable(drawable)
        imageView.alpha = if (!ambient && state in setOf(CoreState.LISTENING, CoreState.SPEAKING)) {
          0.94f + audioLevel.coerceIn(0f, 1f) * 0.06f
        } else {
          1f
        }
      },
      modifier = Modifier.fillMaxSize()
    )

    // Orb tap layer stays behind interactive bottom controls so pills never lose clicks
    Box(
      modifier = Modifier
        .matchParentSize()
        .pointerInput(Unit) { detectTapGestures { onTapOrb() } }
    )

    // Clock & Date (matches watchface.xml y=48 & y=108)
    Column(
      horizontalAlignment = Alignment.CenterHorizontally,
      modifier = Modifier
        .align(Alignment.TopCenter)
        .padding(top = (48f * scale).dp)
    ) {
      WearText(
        text = SimpleDateFormat("HH:mm", Locale.US).format(Date(now)),
        color = if (ambient) Color(0x99FFF4FA) else Color(0xFFFFF5FA),
        size = 42f * scale,
        weight = FontWeight.Medium,
        align = TextAlign.Center
      )
      if (!ambient) {
        WearText(
          text = SimpleDateFormat("EEE dd", Locale.US).format(Date(now)).uppercase(Locale.US),
          color = Color(0xCCFF85B8),
          size = 12f * scale,
          align = TextAlign.Center
        )
      }
    }

    if (!ambient) {
      // Left stats (matches watchface.xml x=50, clearing y=215..235 notification dot)
      Box(
        modifier = Modifier
          .offset(x = (50f * scale).dp, y = (160f * scale).dp)
          .width((114f * scale).dp)
      ) {
        WearText(
          text = "BAT ${telemetry.watchBattery?.let { "$it%" } ?: "--"}",
          color = Color(0xFFFFD6E8),
          size = 12f * scale,
          weight = FontWeight.Medium,
          modifier = Modifier.offset(y = 0.dp)
        )
        WearText(
          text = "HR ${telemetry.heartRate ?: "--"}",
          color = Color(0xFFFFD6E8),
          size = 12f * scale,
          weight = FontWeight.Medium,
          modifier = Modifier.offset(y = (28f * scale).dp)
        )
        WearText(
          text = "STEP ${telemetry.steps ?: "--"}",
          color = Color(0xFFFFD6E8),
          size = 12f * scale,
          weight = FontWeight.Medium,
          modifier = Modifier.offset(y = (90f * scale).dp)
        )
      }

      // Right stats (matches watchface.xml x=306..402 + МосТех MT)
      Column(
        horizontalAlignment = Alignment.End,
        verticalArrangement = Arrangement.spacedBy((12f * scale).dp),
        modifier = Modifier
          .align(Alignment.TopEnd)
          .padding(top = (150f * scale).dp, end = (48f * scale).dp)
          .width((98f * scale).dp)
      ) {
        WearText(
          text = if (telemetry.pcOnline) "PC ${telemetry.pcCpu?.let { "$it%" } ?: "ON"}" else "PC OFF",
          color = Color(0xFF72EFFF),
          size = 11.5f * scale,
          align = TextAlign.End,
          weight = FontWeight.Medium
        )
        WearText(
          text = if (telemetry.mostechOnline) "MT ${telemetry.mostechCpu?.let { "$it%" } ?: "ON"}" else "MT OFF",
          color = if (telemetry.mostechOnline) Color(0xFF8CFFCB) else Color(0x80FFF4FA),
          size = 11.5f * scale,
          align = TextAlign.End,
          weight = FontWeight.Medium
        )
        WearText(
          text = if (telemetry.phoneLink == "online") {
            "A34 ${telemetry.phoneBattery?.let { "$it%" } ?: "ON"}"
          } else {
            "A34 --"
          },
          color = Color(0xFFFFF4FA),
          size = 11.5f * scale,
          align = TextAlign.End,
          weight = FontWeight.Medium
        )
        WearText(
          text = if (telemetry.vpsOnline) "VPS ${telemetry.ping?.let { "${it}MS" } ?: "ON"}" else "VPS OFF",
          color = Color(0xFFC584FF),
          size = 11.5f * scale,
          align = TextAlign.End,
          weight = FontWeight.Medium
        )
      }

      // Bottom reply / status + always-accessible Pinch mode & Mir Pay pills
      Column(
        horizontalAlignment = Alignment.CenterHorizontally,
        modifier = Modifier
          .align(Alignment.BottomCenter)
          .padding(start = (42f * scale).dp, end = (42f * scale).dp, bottom = (34f * scale).dp)
      ) {
        if (reply.isNotBlank()) {
          WearText(
            text = reply.take(64),
            color = Color(0xE6FFF4FA),
            size = 14.5f * scale,
            align = TextAlign.Center,
            orbitron = false
          )
          Spacer(Modifier.height((4f * scale).dp))
        }
        WearText(
          text = state.label,
          color = state.color,
          size = 14.5f * scale,
          align = TextAlign.Center,
          orbitron = false
        )
        Spacer(Modifier.height((6f * scale).dp))
        Row(
          horizontalArrangement = Arrangement.spacedBy(8.dp),
          verticalAlignment = Alignment.CenterVertically
        ) {
          Box(
            modifier = Modifier
              .clip(RoundedCornerShape(14.dp))
              .background(if (pinchWakeActive) Color(0x3672EFFF) else Color(0x1CFFFFFF))
              .border(
                0.8.dp,
                if (pinchWakeActive) Color(0xB372EFFF) else Color(0x4DFFF4FA),
                RoundedCornerShape(14.dp)
              )
              .clickable { onTogglePinchWake() }
              .padding(horizontal = 12.dp, vertical = 6.dp)
          ) {
            WearText(
              text = pinchWakeBadge,
              color = if (pinchWakeActive) Color(0xFF72EFFF) else Color(0xCCFFF4FA),
              size = 10.5f * scale,
              align = TextAlign.Center
            )
          }
          if (showMirPayShortcut) {
            Box(
              modifier = Modifier
                .clip(RoundedCornerShape(14.dp))
                .background(Color(0x2672EFFF))
                .border(0.8.dp, Color(0x6672EFFF), RoundedCornerShape(14.dp))
                .clickable { onOpenMirPay() }
                .padding(horizontal = 12.dp, vertical = 6.dp)
            ) {
              WearText(
                text = "MIR PAY",
                color = Color(0xE672EFFF),
                size = 10.5f * scale,
                align = TextAlign.Center
              )
            }
          }
        }
      }
    }
  }
}

@Composable
private fun WearText(
  text: String,
  color: Color,
  size: Float,
  align: TextAlign = TextAlign.Start,
  weight: FontWeight = FontWeight.Normal,
  orbitron: Boolean = true,
  modifier: Modifier = Modifier
) {
  androidx.compose.material3.Text(
    text = text,
    color = color,
    fontFamily = if (orbitron) Orbitron else FontFamily.Default,
    fontSize = size.sp,
    fontWeight = weight,
    textAlign = align,
    maxLines = 2,
    modifier = modifier
  )
}
