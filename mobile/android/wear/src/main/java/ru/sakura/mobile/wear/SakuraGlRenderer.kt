package ru.sakura.mobile.wear

import android.opengl.GLES30
import android.opengl.GLSurfaceView
import android.os.SystemClock
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.acos
import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Native OpenGL ES 3.0 3D renderer for SakuraOS on Galaxy Watch 4 (Mali-G68, 60 FPS).
 * Implements the mathematical model of design/sakura_orb_reference.html:
 * - 160-node 3D Fibonacci neural swarm (outer & inner depth shells)
 * - Full 3D synapse mesh with traveling neural waves & balanced HDR core glow
 * - Two tilted 3D orbit rings + AoD contour
 * - 14 3D notched sakura petals with slow airy drift
 * - Strict dt phase accumulation (angle += dt * speed) with zero spin bursts
 */
class SakuraGlRenderer : GLSurfaceView.Renderer {

  private data class StateConfig(
    val rotSpeed: Float,
    val driftSpeed: Float,
    val pulseSpeed: Float,
    val synapseBoost: Float,
    val waveAmp: Float,
    val audioSim: Float,
    val petalSpeed: Float,
    val aod: Float
  )

  /**
   * State color palette synchronized 1-to-1 with design/sakura-neural-core.tokens.json:
   * - Sakura Pink:   #FF64A4 -> (1.000, 0.392, 0.643)
   * - Sakura Light:  #FF85B8 -> (1.000, 0.522, 0.722)
   * - Pearl:         #FFF4FA -> (1.000, 0.957, 0.980)
   * - Jarvis Cyan:   #72EFFF -> (0.447, 0.937, 1.000)
   * - Thought Purple:#C584FF -> (0.773, 0.518, 1.000)
   * - Alert Coral:   #FF5C7A -> (1.000, 0.361, 0.478)
   * - Offline Slate: #7A6E88 -> (0.478, 0.431, 0.533)
   */
  private data class StatePalette(
    val core0R: Float, val core0G: Float, val core0B: Float,
    val core1R: Float, val core1G: Float, val core1B: Float,
    val core2R: Float, val core2G: Float, val core2B: Float,
    val synPR: Float, val synPG: Float, val synPB: Float,
    val synAR: Float, val synAG: Float, val synAB: Float,
    val ring1R: Float, val ring1G: Float, val ring1B: Float,
    val ring2R: Float, val ring2G: Float, val ring2B: Float,
    val petalBaseR: Float, val petalBaseG: Float, val petalBaseB: Float,
    val petalMidR: Float, val petalMidG: Float, val petalMidB: Float,
    val petalTipR: Float, val petalTipG: Float, val petalTipB: Float
  )

  private val palettes = mapOf(
    CoreState.WAITING to StatePalette(
      0.72f, 0.68f, 0.77f,  0.478f, 0.431f, 0.533f,  0.30f, 0.26f, 0.35f,
      0.478f, 0.431f, 0.533f,  0.60f, 0.54f, 0.68f,
      0.478f, 0.431f, 0.533f,  0.38f, 0.34f, 0.45f,
      0.478f, 0.431f, 0.533f,  0.62f, 0.57f, 0.68f,  0.80f, 0.76f, 0.85f
    ),
    CoreState.IDLE to StatePalette(
      1.000f, 0.957f, 0.980f,  1.000f, 0.392f, 0.643f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.392f, 0.643f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.522f, 0.722f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.392f, 0.643f,  1.000f, 0.522f, 0.722f,  1.000f, 0.957f, 0.980f
    ),
    CoreState.LISTENING to StatePalette(
      1.000f, 0.957f, 0.980f,  0.447f, 0.937f, 1.000f,  1.000f, 0.392f, 0.643f,
      0.447f, 0.937f, 1.000f,  1.000f, 0.522f, 0.722f,
      0.447f, 0.937f, 1.000f,  1.000f, 0.392f, 0.643f,
      0.447f, 0.937f, 1.000f,  1.000f, 0.522f, 0.722f,  1.000f, 0.957f, 0.980f
    ),
    CoreState.THINKING to StatePalette(
      1.000f, 0.957f, 0.980f,  0.773f, 0.518f, 1.000f,  0.447f, 0.937f, 1.000f,
      0.773f, 0.518f, 1.000f,  0.447f, 0.937f, 1.000f,
      0.773f, 0.518f, 1.000f,  0.447f, 0.937f, 1.000f,
      0.773f, 0.518f, 1.000f,  0.447f, 0.937f, 1.000f,  1.000f, 0.957f, 0.980f
    ),
    CoreState.SPEAKING to StatePalette(
      1.000f, 0.957f, 0.980f,  1.000f, 0.522f, 0.722f,  0.773f, 0.518f, 1.000f,
      1.000f, 0.522f, 0.722f,  0.773f, 0.518f, 1.000f,
      1.000f, 0.522f, 0.722f,  0.773f, 0.518f, 1.000f,
      1.000f, 0.392f, 0.643f,  1.000f, 0.522f, 0.722f,  1.000f, 0.957f, 0.980f
    ),
    CoreState.ALERT to StatePalette(
      1.000f, 0.957f, 0.980f,  1.000f, 0.361f, 0.478f,  1.000f, 0.392f, 0.643f,
      1.000f, 0.361f, 0.478f,  1.000f, 0.522f, 0.722f,
      1.000f, 0.361f, 0.478f,  1.000f, 0.522f, 0.722f,
      1.000f, 0.361f, 0.478f,  1.000f, 0.522f, 0.722f,  1.000f, 0.957f, 0.980f
    ),
    CoreState.AOD to StatePalette(
      1.000f, 0.522f, 0.722f,  1.000f, 0.392f, 0.643f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.392f, 0.643f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.392f, 0.643f,  0.447f, 0.937f, 1.000f,
      1.000f, 0.392f, 0.643f,  1.000f, 0.522f, 0.722f,  1.000f, 0.957f, 0.980f
    )
  )

  private data class SwarmNode(
    val phi: Float,
    val theta: Float,
    val shell: Float,
    val size: Float,
    val cyan: Boolean,
    val phase: Float
  )

  private data class ProjectedNode(
    var x: Float = 0f,
    var y: Float = 0f,
    var rx: Float = 0f,
    var ry: Float = 0f,
    var rz: Float = 0f,
    var s: Float = 1f,
    val cyan: Boolean = false,
    val size: Float = 1f,
    val phase: Float = 0f
  )

  private data class Petal(
    var nx: Float,
    var ny: Float,
    val size: Float,
    val alpha: Float,
    var rx: Float,
    var ry: Float,
    var rz: Float,
    val vrx: Float,
    val vry: Float,
    val vrz: Float,
    val vx: Float,
    val vy: Float,
    val phase: Float
  )

  private val configs = mapOf(
    CoreState.WAITING to StateConfig(0.09f, 0.12f, 0.9f, 0.28f, 0.018f, 0.03f, 0.14f, 0.0f),
    CoreState.IDLE to StateConfig(0.12f, 0.16f, 1.2f, 0.42f, 0.025f, 0.06f, 0.16f, 0.0f),
    CoreState.LISTENING to StateConfig(0.16f, 0.22f, 2.0f, 0.78f, 0.050f, 0.52f, 0.19f, 0.0f),
    CoreState.THINKING to StateConfig(0.18f, 0.26f, 2.8f, 0.95f, 0.045f, 0.18f, 0.21f, 0.0f),
    CoreState.SPEAKING to StateConfig(0.17f, 0.24f, 2.4f, 0.85f, 0.070f, 0.75f, 0.21f, 0.0f),
    CoreState.ALERT to StateConfig(0.18f, 0.25f, 3.4f, 0.90f, 0.080f, 0.40f, 0.22f, 0.0f),
    CoreState.AOD to StateConfig(0.04f, 0.05f, 0.5f, 0.12f, 0.000f, 0.00f, 0.04f, 1.0f)
  )

  @Volatile
  private var targetState: CoreState = CoreState.IDLE

  @Volatile
  private var externalAudioLevel: Float? = null

  private var viewW = 450f
  private var viewH = 450f
  @Volatile
  private var lastTickNs = 0L

  // Live interpolated parameters
  private var liveRotSpeed = 0.12f
  private var liveDriftSpeed = 0.16f
  private var livePulseSpeed = 1.2f
  private var liveSynapseBoost = 0.42f
  private var liveWaveAmp = 0.025f
  private var livePetalSpeed = 0.16f
  private var liveAod = 0.0f
  private var liveAudio = 0.0f
  private var liveListenMix = 0.0f
  private var liveThinkMix = 0.0f

  // Live interpolated palette channels (initialized to IDLE)
  private var liveCore0R = 1.000f; private var liveCore0G = 0.957f; private var liveCore0B = 0.980f
  private var liveCore1R = 1.000f; private var liveCore1G = 0.392f; private var liveCore1B = 0.643f
  private var liveCore2R = 0.447f; private var liveCore2G = 0.937f; private var liveCore2B = 1.000f
  private var liveSynPR = 1.000f; private var liveSynPG = 0.392f; private var liveSynPB = 0.643f
  private var liveSynAR = 0.447f; private var liveSynAG = 0.937f; private var liveSynAB = 1.000f
  private var liveRing1R = 1.000f; private var liveRing1G = 0.522f; private var liveRing1B = 0.722f
  private var liveRing2R = 0.447f; private var liveRing2G = 0.937f; private var liveRing2B = 1.000f
  private var livePetalBaseR = 1.000f; private var livePetalBaseG = 0.392f; private var livePetalBaseB = 0.643f
  private var livePetalMidR = 1.000f; private var livePetalMidG = 0.522f; private var livePetalMidB = 0.722f
  private var livePetalTipR = 1.000f; private var livePetalTipG = 0.957f; private var livePetalTipB = 0.980f

  // Strictly dt-accumulated phases
  private var orbRotY = 0f
  private var orbRotX = 0f
  private var driftPhase = 0f
  private var pulsePhase = 0f
  private var ringPhase = 0f
  private var tiltPhase = 0f
  private var nodePhase = 0f
  private var audioPhaseA = 0f
  private var audioPhaseB = 0f
  private var audioPhaseC = 0f

  private val swarmNodes: Array<SwarmNode>
  private val projected: Array<ProjectedNode>
  private val petals: Array<Petal>
  private val petalLocalOutline: FloatArray

  private var randomSeed = 2202L

  // GL programs & attribute locations
  private var coreProgram = 0
  private var corePosLoc = 0
  private var coreUvLoc = 0
  private var coreColorsLoc = 0
  private var coreOpacityLoc = 0

  private var colorProgram = 0
  private var colorPosLoc = 0
  private var colorColLoc = 0

  private var pointProgram = 0
  private var pointPosLoc = 0
  private var pointSizeLoc = 0
  private var pointColLoc = 0

  private var petalProgram = 0
  private var petalPosLoc = 0
  private var petalGradLoc = 0
  private var petalEdgeLoc = 0
  private var petalColBaseLoc = 0
  private var petalColMidLoc = 0
  private var petalColTipLoc = 0
  private var petalAlphaLoc = 0

  // Reusable direct buffers (zero per-frame allocations)
  private val coreQuadBuffer: FloatBuffer = createFloatBuffer(4 * 4)
  private val lineBuffer: FloatBuffer = createFloatBuffer(MAX_LINE_VERTICES * 6)
  private val pointBuffer: FloatBuffer = createFloatBuffer(SWARM_COUNT * 7)
  private val ringBuffer: FloatBuffer = createFloatBuffer((RING_SEGMENTS + 1) * 6)
  private val petalBuffer: FloatBuffer = createFloatBuffer(PETAL_TRIANGLES * 3 * 4)

  private val matRx = FloatArray(3)

  init {
    val goldenAngle = PI.toFloat() * (1f + sqrt(5f))
    swarmNodes = Array(SWARM_COUNT) { i ->
      val phi = acos(1f - (2f * (i + 0.5f)) / SWARM_COUNT)
      val theta = goldenAngle * i
      val shell = if (i % 4 == 0) 0.66f else (0.90f + (i % 3) * 0.06f)
      SwarmNode(
        phi = phi,
        theta = theta,
        shell = shell,
        size = 1.05f + (i % 4) * 0.38f,
        cyan = i % 3 == 0,
        phase = (i * 0.73f) % TAU
      )
    }
    projected = Array(SWARM_COUNT) { i ->
      ProjectedNode(cyan = swarmNodes[i].cyan, size = swarmNodes[i].size, phase = swarmNodes[i].phase)
    }

    petals = Array(PETAL_COUNT) {
      val phase = seededRandom() * TAU
      Petal(
        nx = 0.08f + seededRandom() * 0.84f,
        ny = 0.08f + seededRandom() * 0.84f,
        size = 7.5f + seededRandom() * 7.5f,
        alpha = 0.56f + seededRandom() * 0.28f,
        rx = seededRandom() * TAU,
        ry = seededRandom() * TAU,
        rz = seededRandom() * TAU,
        vrx = (seededRandom() - 0.5f) * 0.015f,
        vry = (seededRandom() - 0.5f) * 0.017f,
        vrz = (seededRandom() - 0.5f) * 0.011f,
        vx = (seededRandom() - 0.35f) * 0.00065f,
        vy = 0.00065f + seededRandom() * 0.00095f,
        phase = phase
      )
    }

    petalLocalOutline = buildPetalOutline()
  }

  fun setCoreState(state: CoreState) {
    targetState = state
  }

  fun setAudioLevel(level: Float?) {
    externalAudioLevel = level?.coerceIn(0f, 1f)
  }

  fun resetFrameClock() {
    lastTickNs = SystemClock.elapsedRealtimeNanos()
  }

  override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
    GLES30.glClearColor(0f, 0f, 0f, 1f)
    GLES30.glDisable(GLES30.GL_DEPTH_TEST)
    GLES30.glEnable(GLES30.GL_BLEND)

    coreProgram = linkProgram(CORE_VERTEX_SHADER, CORE_FRAGMENT_SHADER)
    corePosLoc = GLES30.glGetAttribLocation(coreProgram, "aPos")
    coreUvLoc = GLES30.glGetAttribLocation(coreProgram, "aUv")
    coreColorsLoc = GLES30.glGetUniformLocation(coreProgram, "uColors")
    coreOpacityLoc = GLES30.glGetUniformLocation(coreProgram, "uOpacity")

    colorProgram = linkProgram(COLOR_VERTEX_SHADER, COLOR_FRAGMENT_SHADER)
    colorPosLoc = GLES30.glGetAttribLocation(colorProgram, "aPos")
    colorColLoc = GLES30.glGetAttribLocation(colorProgram, "aColor")

    pointProgram = linkProgram(POINT_VERTEX_SHADER, POINT_FRAGMENT_SHADER)
    pointPosLoc = GLES30.glGetAttribLocation(pointProgram, "aPos")
    pointSizeLoc = GLES30.glGetAttribLocation(pointProgram, "aPointSize")
    pointColLoc = GLES30.glGetAttribLocation(pointProgram, "aColor")

    petalProgram = linkProgram(PETAL_VERTEX_SHADER, PETAL_FRAGMENT_SHADER)
    petalPosLoc = GLES30.glGetAttribLocation(petalProgram, "aPos")
    petalGradLoc = GLES30.glGetAttribLocation(petalProgram, "aGrad")
    petalEdgeLoc = GLES30.glGetAttribLocation(petalProgram, "aEdge")
    petalColBaseLoc = GLES30.glGetUniformLocation(petalProgram, "uColBase")
    petalColMidLoc = GLES30.glGetUniformLocation(petalProgram, "uColMid")
    petalColTipLoc = GLES30.glGetUniformLocation(petalProgram, "uColTip")
    petalAlphaLoc = GLES30.glGetUniformLocation(petalProgram, "uAlpha")

    lastTickNs = SystemClock.elapsedRealtimeNanos()
  }

  override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
    viewW = max(1, width).toFloat()
    viewH = max(1, height).toFloat()
    GLES30.glViewport(0, 0, width, height)
  }

  override fun onDrawFrame(gl: GL10?) {
    val nowNs = SystemClock.elapsedRealtimeNanos()
    val rawDt = if (lastTickNs == 0L) 0.016f else (nowNs - lastTickNs) / 1_000_000_000f
    lastTickNs = nowNs
    val dt = rawDt.coerceIn(0f, 0.05f)

    val st = targetState
    val cfg = configs[st] ?: configs.getValue(CoreState.IDLE)
    val pal = palettes[st] ?: palettes.getValue(CoreState.IDLE)
    val k = 1f - exp(-dt * 4.0f)

    liveRotSpeed = lerp(liveRotSpeed, cfg.rotSpeed, k)
    liveDriftSpeed = lerp(liveDriftSpeed, cfg.driftSpeed, k)
    livePulseSpeed = lerp(livePulseSpeed, cfg.pulseSpeed, k)
    liveSynapseBoost = lerp(liveSynapseBoost, cfg.synapseBoost, k)
    liveWaveAmp = lerp(liveWaveAmp, cfg.waveAmp, k)
    livePetalSpeed = lerp(livePetalSpeed, cfg.petalSpeed, k)
    liveAod = lerp(liveAod, cfg.aod, k)
    liveListenMix = lerp(liveListenMix, if (st == CoreState.LISTENING) 1f else 0f, k)
    liveThinkMix = lerp(liveThinkMix, if (st == CoreState.THINKING) 1f else 0f, k)

    liveCore0R = lerp(liveCore0R, pal.core0R, k)
    liveCore0G = lerp(liveCore0G, pal.core0G, k)
    liveCore0B = lerp(liveCore0B, pal.core0B, k)
    liveCore1R = lerp(liveCore1R, pal.core1R, k)
    liveCore1G = lerp(liveCore1G, pal.core1G, k)
    liveCore1B = lerp(liveCore1B, pal.core1B, k)
    liveCore2R = lerp(liveCore2R, pal.core2R, k)
    liveCore2G = lerp(liveCore2G, pal.core2G, k)
    liveCore2B = lerp(liveCore2B, pal.core2B, k)
    liveSynPR = lerp(liveSynPR, pal.synPR, k)
    liveSynPG = lerp(liveSynPG, pal.synPG, k)
    liveSynPB = lerp(liveSynPB, pal.synPB, k)
    liveSynAR = lerp(liveSynAR, pal.synAR, k)
    liveSynAG = lerp(liveSynAG, pal.synAG, k)
    liveSynAB = lerp(liveSynAB, pal.synAB, k)
    liveRing1R = lerp(liveRing1R, pal.ring1R, k)
    liveRing1G = lerp(liveRing1G, pal.ring1G, k)
    liveRing1B = lerp(liveRing1B, pal.ring1B, k)
    liveRing2R = lerp(liveRing2R, pal.ring2R, k)
    liveRing2G = lerp(liveRing2G, pal.ring2G, k)
    liveRing2B = lerp(liveRing2B, pal.ring2B, k)
    livePetalBaseR = lerp(livePetalBaseR, pal.petalBaseR, k)
    livePetalBaseG = lerp(livePetalBaseG, pal.petalBaseG, k)
    livePetalBaseB = lerp(livePetalBaseB, pal.petalBaseB, k)
    livePetalMidR = lerp(livePetalMidR, pal.petalMidR, k)
    livePetalMidG = lerp(livePetalMidG, pal.petalMidG, k)
    livePetalMidB = lerp(livePetalMidB, pal.petalMidB, k)
    livePetalTipR = lerp(livePetalTipR, pal.petalTipR, k)
    livePetalTipG = lerp(livePetalTipG, pal.petalTipG, k)
    livePetalTipB = lerp(livePetalTipB, pal.petalTipB, k)

    val extAudio = externalAudioLevel
    val rawAudio = if (extAudio != null) {
      extAudio
    } else {
      audioPhaseA += dt * 7.1f
      audioPhaseB += dt * 13.6f
      audioPhaseC += dt * 3.2f
      val wave = 0.5f + 0.5f * (sin(audioPhaseA) * 0.45f + sin(audioPhaseB) * 0.35f + cos(audioPhaseC) * 0.20f)
      wave * cfg.audioSim
    }
    liveAudio = lerp(liveAudio, rawAudio, 1f - exp(-dt * 12f))

    // Strict dt accumulation — zero spinning jumps across state switches
    orbRotY = (orbRotY + dt * liveRotSpeed) % TAU
    tiltPhase = (tiltPhase + dt * 0.22f) % TAU
    orbRotX = sin(tiltPhase) * 0.24f
    driftPhase = (driftPhase + dt * liveDriftSpeed) % TAU
    pulsePhase = (pulsePhase + dt * livePulseSpeed) % TAU
    ringPhase = (ringPhase + dt * 0.24f) % TAU
    nodePhase = (nodePhase + dt * 0.55f) % TAU

    // Pure AMOLED black background
    GLES30.glClear(GLES30.GL_COLOR_BUFFER_BIT)

    val cx = viewW * 0.5f
    val cy = viewH * 0.5f
    val minDim = min(viewW, viewH)
    val baseR = minDim * (0.185f + sin(pulsePhase) * 0.006f + liveAudio * 0.022f)
    val aodFade = 1f - liveAod * 0.86f

    // Additive HDR pipeline for core glow, synapses, nodes & rings
    GLES30.glBlendFunc(GLES30.GL_SRC_ALPHA, GLES30.GL_ONE)

    drawCoreGlow(cx, cy, baseR, aodFade)
    projectSwarmNodes(cx, cy, baseR)
    drawSynapseMesh(baseR, aodFade)
    drawNodes(minDim, baseR, aodFade)
    drawOrbitRings(cx, cy, baseR)

    // Standard alpha blending for solid gradient sakura petals
    if (liveAod < 0.92f) {
      GLES30.glBlendFunc(GLES30.GL_SRC_ALPHA, GLES30.GL_ONE_MINUS_SRC_ALPHA)
      drawPetals(cx, cy, minDim, dt)
    }
  }

  private fun drawCoreGlow(cx: Float, cy: Float, baseR: Float, aodFade: Float) {
    val glowR = baseR * 1.15f
    val x0 = toNdcX(cx - glowR)
    val x1 = toNdcX(cx + glowR)
    val y0 = toNdcY(cy + glowR)
    val y1 = toNdcY(cy - glowR)

    coreQuadBuffer.clear()
    coreQuadBuffer.put(x0).put(y0).put(-1f).put(-1f)
    coreQuadBuffer.put(x1).put(y0).put(1f).put(-1f)
    coreQuadBuffer.put(x0).put(y1).put(-1f).put(1f)
    coreQuadBuffer.put(x1).put(y1).put(1f).put(1f)
    coreQuadBuffer.flip()

    GLES30.glUseProgram(coreProgram)
    coreQuadBuffer.position(0)
    GLES30.glVertexAttribPointer(corePosLoc, 2, GLES30.GL_FLOAT, false, 16, coreQuadBuffer)
    GLES30.glEnableVertexAttribArray(corePosLoc)
    coreQuadBuffer.position(2)
    GLES30.glVertexAttribPointer(coreUvLoc, 2, GLES30.GL_FLOAT, false, 16, coreUvBufferOffset(coreQuadBuffer))
    GLES30.glEnableVertexAttribArray(coreUvLoc)

    // Balanced HDR core (never overexposes center to solid white!)
    val colors = floatArrayOf(
      liveCore0R, liveCore0G, liveCore0B, (0.19f + liveAudio * 0.12f) * aodFade,
      liveCore1R, liveCore1G, liveCore1B, (0.14f + liveAudio * 0.09f) * aodFade,
      liveCore2R, liveCore2G, liveCore2B, 0.055f * aodFade
    )
    GLES30.glUniform4fv(coreColorsLoc, 3, colors, 0)
    GLES30.glUniform1f(coreOpacityLoc, 1.0f)

    GLES30.glDrawArrays(GLES30.GL_TRIANGLE_STRIP, 0, 4)
    GLES30.glDisableVertexAttribArray(corePosLoc)
    GLES30.glDisableVertexAttribArray(coreUvLoc)
  }

  private fun projectSwarmNodes(cx: Float, cy: Float, baseR: Float) {
    for (i in 0 until SWARM_COUNT) {
      val n = swarmNodes[i]
      val wave = sin(n.phi * 4.0f - pulsePhase + n.phase) * (liveWaveAmp + liveAudio * 0.11f)
      val r = baseR * (n.shell + wave)
      val rotDir = if (n.shell > 0.85f) 1f else -1f
      val th = n.theta + driftPhase * rotDir * (if (n.shell > 0.85f) 0.6f else 0.45f)
      val ph = n.phi + sin(nodePhase + n.phase) * 0.05f

      val sinPh = sin(ph)
      val x0 = r * sinPh * cos(th)
      val y0 = r * cos(ph)
      val z0 = r * sinPh * sin(th)

      rot3D(x0, y0, z0, orbRotX, orbRotY, 0f, matRx)
      val rx = matRx[0]
      val ry = matRx[1]
      val rz = matRx[2]
      val s = 420f / (420f - rz)

      val p = projected[i]
      p.x = cx + rx * s
      p.y = cy + ry * s
      p.rx = rx
      p.ry = ry
      p.rz = rz
      p.s = s
    }
  }

  private fun drawSynapseMesh(baseR: Float, aodFade: Float) {
    val linkDist3D = baseR * 0.45f
    val linkDistSq = linkDist3D * linkDist3D
    lineBuffer.clear()
    var vertexCount = 0

    for (i in 0 until SWARM_COUNT) {
      val a = projected[i]
      for (j in i + 1 until SWARM_COUNT) {
        if (vertexCount + 2 > MAX_LINE_VERTICES) break
        val b = projected[j]
        val dx = a.rx - b.rx
        val dy = a.ry - b.ry
        val dz = a.rz - b.rz
        val d2 = dx * dx + dy * dy + dz * dz
        if (d2 >= linkDistSq) continue

        val dist = sqrt(d2)
        val strength = 1f - dist / linkDist3D
        val avgZ = (a.rz + b.rz) * 0.5f
        val depth = max(0.18f, (avgZ + baseR) / (2f * baseR))

        val neuralWave = 0.5f + 0.5f * sin(((a.ry + b.ry) / baseR) * 3.2f - pulsePhase * 2f)
        val waveBoost = lerp(0.85f, 0.55f + neuralWave * 0.75f, 1f - (1f - liveThinkMix) * (1f - liveListenMix))
        // Clamped alpha prevents additive over-saturation in center
        val rawAlpha = strength * (0.16f + liveSynapseBoost * 0.34f) * depth * waveBoost * aodFade
        val alpha = min(0.42f, rawAlpha)
        if (alpha <= 0.02f) continue

        val isAccentLink = a.cyan && b.cyan
        val thinkHighlight = if (liveThinkMix > 0.3f && neuralWave > 0.72f) liveThinkMix else 0f

        var r = if (isAccentLink) liveSynAR else liveSynPR
        var g = if (isAccentLink) liveSynAG else liveSynPG
        var bl = if (isAccentLink) liveSynAB else liveSynPB
        if (thinkHighlight > 0f) {
          r = lerp(r, liveCore0R, thinkHighlight * 0.6f)
          g = lerp(g, liveCore0G, thinkHighlight * 0.6f)
          bl = lerp(bl, liveCore0B, thinkHighlight * 0.6f)
        }

        val ax = toNdcX(a.x)
        val ay = toNdcY(a.y)
        val bx = toNdcX(b.x)
        val by = toNdcY(b.y)

        lineBuffer.put(ax).put(ay).put(r).put(g).put(bl).put(alpha)
        lineBuffer.put(bx).put(by).put(r).put(g).put(bl).put(alpha)
        vertexCount += 2
      }
    }

    if (vertexCount == 0) return
    lineBuffer.flip()

    GLES30.glUseProgram(colorProgram)
    GLES30.glLineWidth(1.5f)
    lineBuffer.position(0)
    GLES30.glVertexAttribPointer(colorPosLoc, 2, GLES30.GL_FLOAT, false, 24, lineBuffer)
    GLES30.glEnableVertexAttribArray(colorPosLoc)
    lineBuffer.position(2)
    GLES30.glVertexAttribPointer(colorColLoc, 4, GLES30.GL_FLOAT, false, 24, lineBuffer)
    GLES30.glEnableVertexAttribArray(colorColLoc)

    GLES30.glDrawArrays(GLES30.GL_LINES, 0, vertexCount)
    GLES30.glDisableVertexAttribArray(colorPosLoc)
    GLES30.glDisableVertexAttribArray(colorColLoc)
  }

  private fun drawNodes(minDim: Float, baseR: Float, aodFade: Float) {
    pointBuffer.clear()
    for (i in 0 until SWARM_COUNT) {
      val p = projected[i]
      val depth = max(0.18f, (p.rz + baseR * 1.1f) / (2.2f * baseR))
      val twinkle = 0.72f + 0.28f * sin(pulsePhase * 2f + p.phase)
      val radiusPx = p.size * p.s * (minDim / 380f) * (0.85f + liveAudio * 0.4f)
      val pointSize = (radiusPx * 2.4f).coerceIn(2.5f, 14f)
      val alpha = depth * twinkle * (0.22f + 0.68f * aodFade)

      val isAccent = p.cyan
      val r = lerp(if (isAccent) liveSynAR else liveSynPR, liveCore0R, 0.35f)
      val g = lerp(if (isAccent) liveSynAG else liveSynPG, liveCore0G, 0.35f)
      val b = lerp(if (isAccent) liveSynAB else liveSynPB, liveCore0B, 0.35f)

      pointBuffer.put(toNdcX(p.x)).put(toNdcY(p.y))
        .put(pointSize)
        .put(r).put(g).put(b).put(alpha)
    }
    pointBuffer.flip()

    GLES30.glUseProgram(pointProgram)
    pointBuffer.position(0)
    GLES30.glVertexAttribPointer(pointPosLoc, 2, GLES30.GL_FLOAT, false, 28, pointBuffer)
    GLES30.glEnableVertexAttribArray(pointPosLoc)
    pointBuffer.position(2)
    GLES30.glVertexAttribPointer(pointSizeLoc, 1, GLES30.GL_FLOAT, false, 28, pointBuffer)
    GLES30.glEnableVertexAttribArray(pointSizeLoc)
    pointBuffer.position(3)
    GLES30.glVertexAttribPointer(pointColLoc, 4, GLES30.GL_FLOAT, false, 28, pointBuffer)
    GLES30.glEnableVertexAttribArray(pointColLoc)

    GLES30.glDrawArrays(GLES30.GL_POINTS, 0, SWARM_COUNT)
    GLES30.glDisableVertexAttribArray(pointPosLoc)
    GLES30.glDisableVertexAttribArray(pointSizeLoc)
    GLES30.glDisableVertexAttribArray(pointColLoc)
  }

  private fun drawOrbitRings(cx: Float, cy: Float, baseR: Float) {
    GLES30.glUseProgram(colorProgram)
    GLES30.glLineWidth(1.6f)

    // Orbit 1 (Primary state ring)
    drawSingleRing(
      cx, cy, baseR * 1.24f,
      1.05f, ringPhase, 0.25f,
      liveRing1R, liveRing1G, liveRing1B, 0.34f * (1f - liveAod * 0.30f)
    )
    // Orbit 2 (Secondary accent ring)
    drawSingleRing(
      cx, cy, baseR * 1.32f,
      -0.88f, -ringPhase, -0.35f,
      liveRing2R, liveRing2G, liveRing2B, 0.26f * (1f - liveAod * 0.45f)
    )
    // Subtle AoD outer contour when sleeping
    if (liveAod > 0.1f) {
      GLES30.glLineWidth(1.4f)
      drawSingleRing(
        cx, cy, baseR * 1.02f,
        0f, 0f, 0f,
        1.000f, 0.392f, 0.643f, 0.26f * liveAod
      )
    }
  }

  private fun drawSingleRing(
    cx: Float,
    cy: Float,
    radius: Float,
    rx: Float,
    ry: Float,
    rz: Float,
    r: Float,
    g: Float,
    b: Float,
    a: Float
  ) {
    ringBuffer.clear()
    for (i in 0..RING_SEGMENTS) {
      val ang = (i.toFloat() / RING_SEGMENTS) * TAU
      rot3D(cos(ang) * radius, sin(ang) * radius, 0f, rx, ry, rz, matRx)
      val s = 420f / (420f - matRx[2])
      ringBuffer.put(toNdcX(cx + matRx[0] * s))
        .put(toNdcY(cy + matRx[1] * s))
        .put(r).put(g).put(b).put(a)
    }
    ringBuffer.flip()

    ringBuffer.position(0)
    GLES30.glVertexAttribPointer(colorPosLoc, 2, GLES30.GL_FLOAT, false, 24, ringBuffer)
    GLES30.glEnableVertexAttribArray(colorPosLoc)
    ringBuffer.position(2)
    GLES30.glVertexAttribPointer(colorColLoc, 4, GLES30.GL_FLOAT, false, 24, ringBuffer)
    GLES30.glEnableVertexAttribArray(colorColLoc)

    GLES30.glDrawArrays(GLES30.GL_LINE_STRIP, 0, RING_SEGMENTS + 1)
    GLES30.glDisableVertexAttribArray(colorPosLoc)
    GLES30.glDisableVertexAttribArray(colorColLoc)
  }

  private fun drawPetals(cx: Float, cy: Float, minDim: Float, dt: Float) {
    GLES30.glUseProgram(petalProgram)

    GLES30.glUniform3f(petalColBaseLoc, livePetalBaseR, livePetalBaseG, livePetalBaseB)
    GLES30.glUniform3f(petalColMidLoc, livePetalMidR, livePetalMidG, livePetalMidB)
    GLES30.glUniform3f(petalColTipLoc, livePetalTipR, livePetalTipG, livePetalTipB)

    val spd = livePetalSpeed * dt * 60f
    for (p in petals) {
      val px = p.nx * viewW
      val py = p.ny * viewH
      val dx = px - cx
      val dy = py - cy
      val dist = hypot(dx, dy) + 1f
      val tx = -dy / dist
      val ty = dx / dist
      val gentleOrbit = 0.00042f

      p.nx += (p.vx + sin(driftPhase + p.phase) * 0.00042f + tx * gentleOrbit) * spd
      p.ny += (p.vy + ty * gentleOrbit) * spd
      p.rx = (p.rx + p.vrx * spd) % TAU
      p.ry = (p.ry + p.vry * spd) % TAU
      p.rz = (p.rz + p.vrz * spd) % TAU

      if (p.ny > 1.08f || p.nx < -0.08f || p.nx > 1.08f) {
        p.nx = seededRandom()
        p.ny = -0.05f
      }

      val nz = cos(p.rx) * cos(p.ry)
      val facing = abs(nz)
      val alpha = p.alpha * (1f - liveAod * 0.95f) * (0.65f + 0.35f * facing)
      if (alpha < 0.02f) continue

      val worldX = p.nx * viewW
      val worldY = p.ny * viewH
      val len = p.size * (minDim / 360f)
      val wid = len * 0.80f

      petalBuffer.clear()
      // Center of petal in local space (0, 0)
      rot3D(0f, 0f, 0f, p.rx, p.ry, p.rz, matRx)
      val cs = 340f / (340f - matRx[2])
      val centerNdcX = toNdcX(worldX + matRx[0] * cs)
      val centerNdcY = toNdcY(worldY + matRx[1] * cs)

      val ringCount = PETAL_TRIANGLES
      for (t in 0 until ringCount) {
        val i0 = t * 2
        val i1 = ((t + 1) % ringCount) * 2
        val lx0 = petalLocalOutline[i0] * wid
        val ly0 = petalLocalOutline[i0 + 1] * len
        val lx1 = petalLocalOutline[i1] * wid
        val ly1 = petalLocalOutline[i1 + 1] * len

        val g0 = ((-petalLocalOutline[i0 + 1] + 0.54f) / 1.04f).coerceIn(0f, 1f)
        val g1 = ((-petalLocalOutline[i1 + 1] + 0.54f) / 1.04f).coerceIn(0f, 1f)

        rot3D(lx0, ly0, 0f, p.rx, p.ry, p.rz, matRx)
        val s0 = 340f / (340f - matRx[2])
        val vx0 = toNdcX(worldX + matRx[0] * s0)
        val vy0 = toNdcY(worldY + matRx[1] * s0)

        rot3D(lx1, ly1, 0f, p.rx, p.ry, p.rz, matRx)
        val s1 = 340f / (340f - matRx[2])
        val vx1 = toNdcX(worldX + matRx[0] * s1)
        val vy1 = toNdcY(worldY + matRx[1] * s1)

        // Triangle: center, edge0, edge1
        petalBuffer.put(centerNdcX).put(centerNdcY).put(0.48f).put(0f)
        petalBuffer.put(vx0).put(vy0).put(g0).put(1f)
        petalBuffer.put(vx1).put(vy1).put(g1).put(1f)
      }
      petalBuffer.flip()

      GLES30.glUniform1f(petalAlphaLoc, alpha)
      petalBuffer.position(0)
      GLES30.glVertexAttribPointer(petalPosLoc, 2, GLES30.GL_FLOAT, false, 16, petalBuffer)
      GLES30.glEnableVertexAttribArray(petalPosLoc)
      petalBuffer.position(2)
      GLES30.glVertexAttribPointer(petalGradLoc, 1, GLES30.GL_FLOAT, false, 16, petalBuffer)
      GLES30.glEnableVertexAttribArray(petalGradLoc)
      petalBuffer.position(3)
      GLES30.glVertexAttribPointer(petalEdgeLoc, 1, GLES30.GL_FLOAT, false, 16, petalBuffer)
      GLES30.glEnableVertexAttribArray(petalEdgeLoc)

      GLES30.glDrawArrays(GLES30.GL_TRIANGLES, 0, PETAL_TRIANGLES * 3)
      GLES30.glDisableVertexAttribArray(petalPosLoc)
      GLES30.glDisableVertexAttribArray(petalGradLoc)
      GLES30.glDisableVertexAttribArray(petalEdgeLoc)
    }
  }

  private fun buildPetalOutline(): FloatArray {
    // Normalized petal outline matching cubic Beziers in sakura_orb_reference.html
    // Coordinates in units of (W, L): base=(0, 0.54), tipR=(0.25, -0.50), tipNotch=(0, -0.32), tipL=(-0.25, -0.50)
    val pts = ArrayList<Float>(PETAL_TRIANGLES * 2)
    fun sampleBezier(
      x0: Float, y0: Float,
      c1x: Float, c1y: Float,
      c2x: Float, c2y: Float,
      x1: Float, y1: Float,
      steps: Int
    ) {
      for (i in 0 until steps) {
        val t = i.toFloat() / steps
        val u = 1f - t
        val x = u * u * u * x0 + 3f * u * u * t * c1x + 3f * u * t * t * c2x + t * t * t * x1
        val y = u * u * u * y0 + 3f * u * u * t * c1y + 3f * u * t * t * c2y + t * t * t * y1
        pts.add(x)
        pts.add(y)
      }
    }
    sampleBezier(0f, 0.54f, 0.58f, 0.20f, 0.62f, -0.36f, 0.25f, -0.50f, 6)
    sampleBezier(0.25f, -0.50f, 0.11f, -0.50f, 0.04f, -0.40f, 0f, -0.32f, 4)
    sampleBezier(0f, -0.32f, -0.04f, -0.40f, -0.11f, -0.50f, -0.25f, -0.50f, 4)
    sampleBezier(-0.25f, -0.50f, -0.62f, -0.36f, -0.58f, 0.20f, 0f, 0.54f, 6)
    return pts.toFloatArray()
  }

  private fun coreUvBufferOffset(buf: FloatBuffer): FloatBuffer = buf

  private fun toNdcX(x: Float): Float = (x / viewW) * 2f - 1f
  private fun toNdcY(y: Float): Float = 1f - (y / viewH) * 2f

  private fun rot3D(x: Float, y: Float, z: Float, rx: Float, ry: Float, rz: Float, out: FloatArray) {
    val cz = cos(rz)
    val sz = sin(rz)
    val x1 = x * cz - y * sz
    val y1 = x * sz + y * cz

    val cx = cos(rx)
    val sx = sin(rx)
    val y2 = y1 * cx - z * sx
    val z2 = y1 * sx + z * cx

    val cy = cos(ry)
    val sy = sin(ry)
    out[0] = x1 * cy + z2 * sy
    out[1] = y2
    out[2] = -x1 * sy + z2 * cy
  }

  private fun seededRandom(): Float {
    randomSeed = (randomSeed * 48271L) % 2147483647L
    return (randomSeed - 1L) / 2147483646f
  }

  private fun lerp(a: Float, b: Float, k: Float): Float = a + (b - a) * k

  private fun createFloatBuffer(floatCount: Int): FloatBuffer =
    ByteBuffer.allocateDirect(floatCount * 4)
      .order(ByteOrder.nativeOrder())
      .asFloatBuffer()

  private fun compileShader(type: Int, src: String): Int {
    val shader = GLES30.glCreateShader(type)
    GLES30.glShaderSource(shader, src)
    GLES30.glCompileShader(shader)
    val status = IntArray(1)
    GLES30.glGetShaderiv(shader, GLES30.GL_COMPILE_STATUS, status, 0)
    if (status[0] == 0) {
      val log = GLES30.glGetShaderInfoLog(shader)
      GLES30.glDeleteShader(shader)
      throw IllegalStateException("GLSL compile error: $log")
    }
    return shader
  }

  private fun linkProgram(vs: String, fs: String): Int {
    val v = compileShader(GLES30.GL_VERTEX_SHADER, vs)
    val f = compileShader(GLES30.GL_FRAGMENT_SHADER, fs)
    val prog = GLES30.glCreateProgram()
    GLES30.glAttachShader(prog, v)
    GLES30.glAttachShader(prog, f)
    GLES30.glLinkProgram(prog)
    GLES30.glDeleteShader(v)
    GLES30.glDeleteShader(f)
    val status = IntArray(1)
    GLES30.glGetProgramiv(prog, GLES30.GL_LINK_STATUS, status, 0)
    if (status[0] == 0) {
      val log = GLES30.glGetProgramInfoLog(prog)
      GLES30.glDeleteProgram(prog)
      throw IllegalStateException("GLSL link error: $log")
    }
    return prog
  }

  companion object {
    private const val SWARM_COUNT = 160
    private const val PETAL_COUNT = 14
    private const val PETAL_TRIANGLES = 20
    private const val RING_SEGMENTS = 72
    private const val MAX_LINE_VERTICES = 6000
    private const val TAU = (PI * 2.0).toFloat()

    private const val CORE_VERTEX_SHADER = """#version 300 es
      in vec2 aPos;
      in vec2 aUv;
      out vec2 vUv;
      void main() {
        vUv = aUv;
        gl_Position = vec4(aPos, 0.0, 1.0);
      }
    """

    private const val CORE_FRAGMENT_SHADER = """#version 300 es
      precision mediump float;
      in vec2 vUv;
      uniform vec4 uColors[3];
      uniform float uOpacity;
      out vec4 fragColor;
      void main() {
        float d = length(vUv);
        if (d >= 1.0) discard;
        vec4 col;
        if (d < 0.34) {
          col = mix(uColors[0], uColors[1], smoothstep(0.0, 0.34, d));
        } else if (d < 0.72) {
          col = mix(uColors[1], uColors[2], smoothstep(0.34, 0.72, d));
        } else {
          col = mix(uColors[2], vec4(0.0), smoothstep(0.72, 1.0, d));
        }
        fragColor = vec4(col.rgb, col.a * uOpacity);
      }
    """

    private const val COLOR_VERTEX_SHADER = """#version 300 es
      in vec2 aPos;
      in vec4 aColor;
      out vec4 vColor;
      void main() {
        vColor = aColor;
        gl_Position = vec4(aPos, 0.0, 1.0);
      }
    """

    private const val COLOR_FRAGMENT_SHADER = """#version 300 es
      precision mediump float;
      in vec4 vColor;
      out vec4 fragColor;
      void main() {
        fragColor = vColor;
      }
    """

    private const val POINT_VERTEX_SHADER = """#version 300 es
      in vec2 aPos;
      in float aPointSize;
      in vec4 aColor;
      out vec4 vColor;
      void main() {
        vColor = aColor;
        gl_PointSize = aPointSize;
        gl_Position = vec4(aPos, 0.0, 1.0);
      }
    """

    private const val POINT_FRAGMENT_SHADER = """#version 300 es
      precision mediump float;
      in vec4 vColor;
      out vec4 fragColor;
      void main() {
        float d = length(gl_PointCoord - vec2(0.5));
        if (d > 0.5) discard;
        float glow = smoothstep(0.5, 0.08, d);
        fragColor = vec4(vColor.rgb, vColor.a * glow);
      }
    """

    private const val PETAL_VERTEX_SHADER = """#version 300 es
      in vec2 aPos;
      in float aGrad;
      in float aEdge;
      out float vGrad;
      out float vEdge;
      void main() {
        vGrad = aGrad;
        vEdge = aEdge;
        gl_Position = vec4(aPos, 0.0, 1.0);
      }
    """

    private const val PETAL_FRAGMENT_SHADER = """#version 300 es
      precision mediump float;
      in float vGrad;
      in float vEdge;
      uniform vec3 uColBase;
      uniform vec3 uColMid;
      uniform vec3 uColTip;
      uniform float uAlpha;
      out vec4 fragColor;
      void main() {
        vec3 base = vGrad < 0.5
          ? mix(uColBase, uColMid, vGrad * 2.0)
          : mix(uColMid, uColTip, (vGrad - 0.5) * 2.0);
        float rim = smoothstep(0.84, 1.0, vEdge) * 0.25;
        vec3 col = mix(base, vec3(1.0, 0.94, 0.98), rim);
        fragColor = vec4(col, uAlpha);
      }
    """
  }
}
