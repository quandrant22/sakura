package ru.sakura.mobile.wear

import android.content.Context
import android.opengl.GLSurfaceView
import android.util.AttributeSet

/**
 * OpenGL ES 3.0 GLSurfaceView supporting dynamic 60 FPS continuous rendering in active mode
 * and 1 frame/minute RENDERMODE_WHEN_DIRTY in AoD / idle sleep.
 */
class SakuraGlSurfaceView @JvmOverloads constructor(
  context: Context,
  attrs: AttributeSet? = null
) : GLSurfaceView(context, attrs) {

  val renderer: SakuraGlRenderer

  init {
    setEGLContextClientVersion(3)
    setEGLConfigChooser(8, 8, 8, 8, 0, 0)
    renderer = SakuraGlRenderer()
    setRenderer(renderer)
    renderMode = RENDERMODE_CONTINUOUSLY
    preserveEGLContextOnPause = true
    isFocusable = false
    isFocusableInTouchMode = false
    isClickable = false
  }

  fun setActiveRenderMode(active: Boolean) {
    val targetMode = if (active) RENDERMODE_CONTINUOUSLY else RENDERMODE_WHEN_DIRTY
    if (renderMode != targetMode) {
      if (active) renderer.resetFrameClock()
      renderMode = targetMode
    }
    if (!active) {
      requestRender()
    }
  }
}
