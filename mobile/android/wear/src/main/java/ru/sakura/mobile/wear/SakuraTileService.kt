package ru.sakura.mobile.wear

import android.content.pm.PackageManager
import androidx.wear.tiles.ActionBuilders
import androidx.wear.tiles.ColorBuilders
import androidx.wear.tiles.DimensionBuilders
import androidx.wear.tiles.LayoutElementBuilders
import androidx.wear.tiles.ModifiersBuilders
import androidx.wear.tiles.RequestBuilders
import androidx.wear.tiles.ResourceBuilders
import androidx.wear.tiles.TileBuilders
import androidx.wear.tiles.TileService
import androidx.wear.tiles.TimelineBuilders
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture

class SakuraTileService : TileService() {
  override fun onTileRequest(requestParams: RequestBuilders.TileRequest):
    ListenableFuture<TileBuilders.Tile> {
    val openAction = ActionBuilders.LaunchAction.Builder()
      .setAndroidActivity(
        ActionBuilders.AndroidActivity.Builder()
          .setPackageName(packageName)
          .setClassName(MainActivity::class.java.name)
          .build()
      )
      .build()

    val openClickable = ModifiersBuilders.Clickable.Builder()
      .setId("open_core")
      .setOnClick(openAction)
      .build()

    val prefs = getSharedPreferences(SakuraWearListenerService.PREFS_NAME, MODE_PRIVATE)
    val pcVal = prefs.getString("pc", "OFF") ?: "OFF"
    val mtVal = prefs.getString("mostech", "OFF") ?: "OFF"
    val a34Val = prefs.getString("phone", "--") ?: "--"
    val vpsVal = prefs.getString("vps", "OFF") ?: "OFF"
    val pinchMode = SakuraPinchSensorService.getMode(this)

    val col = LayoutElementBuilders.Column.Builder()
      .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
      .addContent(
        LayoutElementBuilders.Text.Builder()
          .setText("SAKURA")
          .setFontStyle(
            LayoutElementBuilders.FontStyle.Builder()
              .setSize(DimensionBuilders.sp(15f))
              .setColor(ColorBuilders.argb(0xFFFF85B8.toInt()))
              .build()
          )
          .build()
      )
      .addContent(
        LayoutElementBuilders.Spacer.Builder()
          .setHeight(DimensionBuilders.dp(6f))
          .build()
      )
      .addContent(
        LayoutElementBuilders.Text.Builder()
          .setText("PC $pcVal · MT $mtVal")
          .setFontStyle(
            LayoutElementBuilders.FontStyle.Builder()
              .setSize(DimensionBuilders.sp(11f))
              .setColor(ColorBuilders.argb(0xFF72EFFF.toInt()))
              .build()
          )
          .build()
      )
      .addContent(
        LayoutElementBuilders.Spacer.Builder()
          .setHeight(DimensionBuilders.dp(3f))
          .build()
      )
      .addContent(
        LayoutElementBuilders.Text.Builder()
          .setText("A34 $a34Val · VPS $vpsVal")
          .setFontStyle(
            LayoutElementBuilders.FontStyle.Builder()
              .setSize(DimensionBuilders.sp(11f))
              .setColor(ColorBuilders.argb(0xFFFFF4FA.toInt()))
              .build()
          )
          .build()
      )
      .addContent(
        LayoutElementBuilders.Spacer.Builder()
          .setHeight(DimensionBuilders.dp(3f))
          .build()
      )
      .addContent(
        LayoutElementBuilders.Text.Builder()
          .setText(pinchMode.badge)
          .setFontStyle(
            LayoutElementBuilders.FontStyle.Builder()
              .setSize(DimensionBuilders.sp(10f))
              .setColor(ColorBuilders.argb(0xFFC584FF.toInt()))
              .build()
          )
          .build()
      )

    val mirPkg = resolveMirPayPackage()
    if (mirPkg != null) {
      val mirAction = ActionBuilders.LaunchAction.Builder()
        .setAndroidActivity(
          ActionBuilders.AndroidActivity.Builder()
            .setPackageName(mirPkg)
            .setClassName(resolveMirPayActivity(mirPkg))
            .build()
        )
        .build()
      val mirClickable = ModifiersBuilders.Clickable.Builder()
        .setId("open_mir_pay")
        .setOnClick(mirAction)
        .build()
      col.addContent(
        LayoutElementBuilders.Spacer.Builder()
          .setHeight(DimensionBuilders.dp(14f))
          .build()
      )
      col.addContent(
        LayoutElementBuilders.Box.Builder()
          .setModifiers(
            ModifiersBuilders.Modifiers.Builder()
              .setClickable(mirClickable)
              .setPadding(
                ModifiersBuilders.Padding.Builder()
                  .setStart(DimensionBuilders.dp(10f))
                  .setEnd(DimensionBuilders.dp(10f))
                  .setTop(DimensionBuilders.dp(4f))
                  .setBottom(DimensionBuilders.dp(4f))
                  .build()
              )
              .setBackground(
                ModifiersBuilders.Background.Builder()
                  .setColor(ColorBuilders.argb(0x2672EFFF))
                  .setCorner(
                    ModifiersBuilders.Corner.Builder()
                      .setRadius(DimensionBuilders.dp(12f))
                      .build()
                  )
                  .build()
              )
              .build()
          )
          .addContent(
            LayoutElementBuilders.Text.Builder()
              .setText("MIR PAY")
              .setFontStyle(
                LayoutElementBuilders.FontStyle.Builder()
                  .setSize(DimensionBuilders.sp(10f))
                  .setColor(ColorBuilders.argb(0xFF72EFFF.toInt()))
                  .build()
              )
              .build()
          )
          .build()
      )
    }

    val box = LayoutElementBuilders.Box.Builder()
      .setWidth(DimensionBuilders.expand())
      .setHeight(DimensionBuilders.expand())
      .setHorizontalAlignment(LayoutElementBuilders.HORIZONTAL_ALIGN_CENTER)
      .setVerticalAlignment(LayoutElementBuilders.VERTICAL_ALIGN_CENTER)
      .setModifiers(
        ModifiersBuilders.Modifiers.Builder()
          .setClickable(openClickable)
          .build()
      )
      .addContent(col.build())
      .build()

    val layout = LayoutElementBuilders.Layout.Builder()
      .setRoot(box)
      .build()
    val timeline = TimelineBuilders.Timeline.Builder()
      .addTimelineEntry(
        TimelineBuilders.TimelineEntry.Builder()
          .setLayout(layout)
          .build()
      )
      .build()
    val tile = TileBuilders.Tile.Builder()
      .setResourcesVersion("1")
      .setTimeline(timeline)
      .build()

    return Futures.immediateFuture(tile)
  }

  private fun resolveMirPayActivity(pkg: String): String {
    val intent = packageManager.getLaunchIntentForPackage(pkg)
    return intent?.component?.className ?: "$pkg.MainActivity"
  }

  private fun resolveMirPayPackage(): String? {
    for (pkg in MIR_PAY_PACKAGES) {
      try {
        packageManager.getPackageInfo(pkg, PackageManager.PackageInfoFlags.of(0))
        return pkg
      } catch (_: Exception) {}
    }
    return null
  }

  override fun onResourcesRequest(requestParams: RequestBuilders.ResourcesRequest):
    ListenableFuture<ResourceBuilders.Resources> =
    Futures.immediateFuture(
      ResourceBuilders.Resources.Builder()
        .setVersion("1")
        .build()
    )

  companion object {
    private val MIR_PAY_PACKAGES = listOf("ru.nspk.mirpay.wear", "ru.nspk.mirpay")
  }
}
