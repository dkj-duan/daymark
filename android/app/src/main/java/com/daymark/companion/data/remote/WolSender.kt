package com.daymark.companion.data.remote

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface

/**
 * 局域网远程开机（Wake-on-LAN）魔术包构造与发送器。
 * - 严格校验 MAC 格式，拒绝全 0 与广播 MAC；
 * - 同时向本机所有 IPv4 网卡广播地址、目标电脑子网广播地址与 255.255.255.255 的 UDP 9/7 端口连续发送 3 轮，
 *   提升路由器与主板网卡唤醒成功率。
 */
object WolSender {
    private val MAC_REGEX = Regex("""^[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}$""")

    fun normalizeMac(raw: String): String {
        val clean = raw.trim().replace('-', ':').uppercase()
        if (!MAC_REGEX.matches(clean)) return ""
        if (clean == "00:00:00:00:00:00" || clean == "FF:FF:FF:FF:FF:FF") return ""
        return clean
    }

    fun buildMagicPacket(mac: String): ByteArray? {
        val norm = normalizeMac(mac)
        if (norm.isEmpty()) return null
        val macBytes = norm.split(":").map { it.toInt(16).toByte() }.toByteArray()
        val packet = ByteArray(6 + 16 * 6)
        for (i in 0 until 6) packet[i] = 0xFF.toByte()
        for (rep in 0 until 16) {
            System.arraycopy(macBytes, 0, packet, 6 + rep * 6, 6)
        }
        return packet
    }

    suspend fun send(mac: String, lanHostHint: String = ""): Result<Int> = withContext(Dispatchers.IO) {
        val payload = buildMagicPacket(mac)
            ?: return@withContext Result.failure(IllegalArgumentException("网卡 MAC 地址无效，请检查格式（如 AA:BB:CC:DD:EE:FF）"))

        val targets = linkedSetOf<InetAddress>()
        runCatching { targets.add(InetAddress.getByName("255.255.255.255")) }

        // 根据电脑历史局域网 IP 推算 /24 子网广播地址
        val ipParts = lanHostHint.trim().split(".")
        if (ipParts.size == 4 && ipParts.all { it.toIntOrNull() in 0..255 }) {
            val subBroadcast = "${ipParts[0]}.${ipParts[1]}.${ipParts[2]}.255"
            runCatching { targets.add(InetAddress.getByName(subBroadcast)) }
        }

        // 收集手机当前所有活跃 IPv4 网卡的广播地址（Wi-Fi 等）
        runCatching {
            val ifaces = NetworkInterface.getNetworkInterfaces()
            while (ifaces != null && ifaces.hasMoreElements()) {
                val ni = ifaces.nextElement()
                if (!ni.isUp || ni.isLoopback) continue
                for (ia in ni.interfaceAddresses) {
                    val bcast = ia.broadcast
                    if (bcast is Inet4Address) targets.add(bcast)
                }
            }
        }

        var sentCount = 0
        var lastError: Throwable? = null
        val ports = intArrayOf(9, 7)

        runCatching {
            DatagramSocket().use { socket ->
                socket.broadcast = true
                repeat(3) { round ->
                    for (addr in targets) {
                        for (port in ports) {
                            try {
                                socket.send(DatagramPacket(payload, payload.size, addr, port))
                                sentCount++
                            } catch (t: Throwable) {
                                lastError = t
                            }
                        }
                    }
                    if (round < 2) delay(60L)
                }
            }
        }.onFailure { lastError = it }

        if (sentCount > 0) {
            Result.success(sentCount)
        } else {
            Result.failure(lastError ?: IllegalStateException("发送唤醒包失败，请确认手机已连接局域网 Wi-Fi"))
        }
    }
}
