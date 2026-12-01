package ru.sakura.mobile.wear

import org.junit.Assert.assertEquals
import org.junit.Test

class DoublePinchDetectorTest {
  @Test
  fun detectsCrispDoublePinchWithoutWristRotation() {
    var hits = 0
    val d = DoublePinchDetector { hits += 1 }
    d.onGyro(0.05f, 0.02f, 0.03f, 0L)
    d.onLinearAccel(0.1f, 0.0f, 0.0f, 0L)
    // Pinch 1 (~3.2 m/s^2 micro-impulse, matches real Watch 4 readings)
    d.onLinearAccel(0.4f, 3.15f, 0.3f, 20L)
    d.onLinearAccel(0.1f, 0.25f, 0.0f, 60L)
    // Gap ~200ms -> Pinch 2
    d.onLinearAccel(0.4f, 3.30f, 0.2f, 260L)
    d.onLinearAccel(0.1f, 0.20f, 0.0f, 300L)

    assertEquals(1, hits)
  }

  @Test
  fun rejectsSharpWristTurn() {
    var hits = 0
    val d = DoublePinchDetector { hits += 1 }
    d.onGyro(2.8f, 0.5f, 0.2f, 10L)
    d.onLinearAccel(0.4f, 3.2f, 0.2f, 20L)
    d.onLinearAccel(0.1f, 0.2f, 0.0f, 60L)
    d.onLinearAccel(0.4f, 3.3f, 0.2f, 260L)
    d.onLinearAccel(0.1f, 0.2f, 0.0f, 300L)

    assertEquals(0, hits)
  }

  @Test
  fun rejectsSinglePinch() {
    var hits = 0
    val d = DoublePinchDetector { hits += 1 }
    d.onGyro(0.05f, 0.02f, 0.03f, 0L)
    d.onLinearAccel(0.4f, 3.2f, 0.2f, 20L)
    d.onLinearAccel(0.1f, 0.20f, 0.0f, 60L)

    assertEquals(0, hits)
  }

  @Test
  fun rejectsSubtleTremorBelowPinchThreshold() {
    var hits = 0
    val d = DoublePinchDetector { hits += 1 }
    d.onGyro(0.05f, 0.02f, 0.03f, 0L)
    d.onLinearAccel(0.1f, 1.05f, 0.1f, 20L)
    d.onLinearAccel(0.1f, 0.20f, 0.0f, 60L)
    d.onLinearAccel(0.1f, 1.15f, 0.1f, 260L)
    d.onLinearAccel(0.1f, 0.20f, 0.0f, 300L)

    assertEquals(0, hits)
  }
}
