package expo.modules.sakurawake

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Cryptographic RFC test vectors verifying Kotlin BLAKE2s-256 (RFC 7693),
 * X25519 (RFC 7748), ChaCha20-Poly1305 (RFC 8439), and securechannel/1 framing.
 */
class SakuraNoiseIKTest {
  private fun hex(s: String): ByteArray {
    val clean = s.replace(" ", "").replace("\n", "")
    return ByteArray(clean.length / 2) { i ->
      clean.substring(i * 2, i * 2 + 2).toInt(16).toByte()
    }
  }

  private fun toHex(b: ByteArray): String = b.joinToString("") { "%02x".format(it) }

  @Test
  fun testBlake2sRfc7693Abc() {
    // RFC 7693 Appendix B: BLAKE2s-256("abc")
    val digest = Blake2s256.hash("abc".toByteArray(Charsets.UTF_8))
    assertEquals(
      "508c5e8c327c14e2e1a72ba34eeb452f37458b209ed63a294d999b4c86675982",
      toHex(digest)
    )
  }

  @Test
  fun testBlake2sEmpty() {
    val digest = Blake2s256.hash(ByteArray(0))
    assertEquals(
      "69217a3079908094e11121d042354a7c1f55b6482ca1a51e1b250dfd1ed0eef9",
      toHex(digest)
    )
  }

  @Test
  fun testX25519Rfc7748Vector() {
    // RFC 7748 Section 6.1 test vector
    val alicePriv = hex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
    val alicePubExpected = hex("8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a")
    val bobPriv = hex("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb")
    val bobPubExpected = hex("de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f")
    val sharedExpected = hex("4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742")

    assertArrayEquals(alicePubExpected, X25519.publicFromPrivate(alicePriv))
    assertArrayEquals(bobPubExpected, X25519.publicFromPrivate(bobPriv))
    assertArrayEquals(sharedExpected, X25519.dh(alicePriv, bobPubExpected))
    assertArrayEquals(sharedExpected, X25519.dh(bobPriv, alicePubExpected))
  }

  @Test
  fun testChaCha20Poly1305Rfc8439Vector() {
    // RFC 8439 Section 2.8.2 test vector
    val key = hex("808182838485868788898a8b8c8d8e8f909192939495969798999a9b9c9d9e9f")
    val nonce = hex("070000004041424344454647")
    val aad = hex("50515253c0c1c2c3c4c5c6c7")
    val pt = "Ladies and Gentlemen of the class of '99: If I could offer you only one tip for the future, sunscreen would be it.".toByteArray(Charsets.UTF_8)
    val expectedCt = hex(
      "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6" +
        "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36" +
        "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc" +
        "3ff4def08e4b7a9de576d26586cec64b6116"
    )
    val expectedTag = hex("1ae10b594f09e26a7e902ecbd0600691")

    val sealed = ChaCha20Poly1305.encrypt(key, nonce, aad, pt)
    assertArrayEquals(expectedCt + expectedTag, sealed)

    val opened = ChaCha20Poly1305.decrypt(key, nonce, aad, sealed)
    assertArrayEquals(pt, opened)
  }

  @Test
  fun testSecureChannelSealAndOpenFragmented() {
    val kSend = Blake2s256.hash("send-key".toByteArray())
    val kRecv = Blake2s256.hash("recv-key".toByteArray())
    val alice = SakuraSecureChannel(NoiseCipherState(kSend), NoiseCipherState(kRecv))
    val bob = SakuraSecureChannel(NoiseCipherState(kRecv), NoiseCipherState(kSend))

    val bigText = "Сакура-канал 24/7 ".repeat(5000) // > 65KB -> fragmented across 2+ TRANSPORT frames
    val frames = alice.sealText(bigText)
    assert(frames.size >= 2)

    val decoded = ArrayList<SakuraSecureChannel.OpenedInner>()
    for (f in frames) decoded.addAll(bob.open(f))
    assertEquals(1, decoded.size)
    assertEquals(SakuraFrames.INNER_DATA, decoded[0].type)
    assertEquals(bigText, String(decoded[0].data, Charsets.UTF_8))
  }
}
