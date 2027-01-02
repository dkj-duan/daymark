package com.daymark.companion.data.crypto

import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * 与电脑端 vigil/mobile/auth.py 逐字节对齐的 HMAC-SHA256 防重放签名器。
 * 规范串：METHOD\nRAW_PATH\nTS\nNONCE\nBODY_SHA256
 */
object Signer {
    private val rng = SecureRandom()
    private const val HEX = "0123456789abcdef"

    fun sha256Hex(bytes: ByteArray): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes)
        return toHex(digest)
    }

    fun generateNonce(bytesLen: Int = 12): String {
        val buf = ByteArray(bytesLen.coerceIn(8, 32))
        rng.nextBytes(buf)
        return toHex(buf)
    }

    fun canonicalString(
        method: String,
        rawPath: String,
        tsSec: Long,
        nonce: String,
        bodySha256: String,
    ): String = buildString {
        append(method.uppercase())
        append('\n')
        append(rawPath)
        append('\n')
        append(tsSec)
        append('\n')
        append(nonce)
        append('\n')
        append(bodySha256.lowercase())
    }

    fun sign(
        secret: String,
        method: String,
        rawPath: String,
        tsSec: Long,
        nonce: String,
        bodySha256: String,
    ): String {
        val canonical = canonicalString(method, rawPath, tsSec, nonce, bodySha256)
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret.toByteArray(Charsets.UTF_8), "HmacSHA256"))
        return toHex(mac.doFinal(canonical.toByteArray(Charsets.UTF_8)))
    }

    private fun toHex(bytes: ByteArray): String {
        val out = CharArray(bytes.size * 2)
        for (i in bytes.indices) {
            val v = bytes[i].toInt() and 0xFF
            out[i * 2] = HEX[v ushr 4]
            out[i * 2 + 1] = HEX[v and 0x0F]
        }
        return String(out)
    }
}
