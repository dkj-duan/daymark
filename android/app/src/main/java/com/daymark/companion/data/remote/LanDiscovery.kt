package com.daymark.companion.data.remote

import android.util.Log
import com.daymark.companion.domain.model.DiscoveredPc
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.NetworkInterface
import java.net.SocketTimeoutException

/**
 * 局域网 UDP 18688 自动发现探测器。
 * 同时探测：
 * 1) 255.255.255.255 全网广播
 * 2) 本机活跃 IPv4 网卡的子网广播地址
 * 3) 10.0.2.2（MuMu / Android 模拟器访问宿主电脑的默认网关地址）
 */
object LanDiscovery {
    private const val TAG = "LanDiscovery"
    const val DEFAULT_DISCOVERY_PORT = 18688
    private val PROBE_BYTES = """{"type":"daymark_discover"}""".toByteArray(Charsets.UTF_8)

    suspend fun discover(
        discoveryPort: Int = DEFAULT_DISCOVERY_PORT,
        timeoutMs: Int = 1400,
    ): List<DiscoveredPc> = withContext(Dispatchers.IO) {
        val found = LinkedHashMap<String, DiscoveredPc>()
        var socket: DatagramSocket? = null
        try {
            socket = DatagramSocket().apply {
                broadcast = true
                soTimeout = 350
            }
            val targets = collectTargets()
            for (addr in targets) {
                try {
                    val packet = DatagramPacket(PROBE_BYTES, PROBE_BYTES.size, addr, discoveryPort)
                    socket.send(packet)
                } catch (e: Exception) {
                    Log.d(TAG, "向 ${addr.hostAddress} 发送探测跳过: ${e.message}")
                }
            }

            val deadline = System.currentTimeMillis() + timeoutMs
            val recvBuf = ByteArray(2048)
            while (System.currentTimeMillis() < deadline) {
                val packet = DatagramPacket(recvBuf, recvBuf.size)
                try {
                    socket.receive(packet)
                } catch (_: SocketTimeoutException) {
                    continue
                }
                val raw = String(packet.data, 0, packet.length, Charsets.UTF_8).trim()
                parseReply(raw, packet.address?.hostAddress.orEmpty())?.let { pc ->
                    val key = pc.pcId.ifBlank { "${pc.ip}:${pc.port}" }
                    found[key] = pc
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "局域网 UDP 自动发现异常", e)
        } finally {
            try {
                socket?.close()
            } catch (_: Exception) {
            }
        }
        found.values.toList()
    }

    private fun collectTargets(): List<InetAddress> {
        val out = LinkedHashSet<InetAddress>()
        runCatching { out.add(InetAddress.getByName("255.255.255.255")) }
        // 兼容 MuMu / AVD 模拟器 NAT 宿主机地址
        runCatching { out.add(InetAddress.getByName("10.0.2.2")) }
        runCatching {
            val ifaces = NetworkInterface.getNetworkInterfaces() ?: return@runCatching
            while (ifaces.hasMoreElements()) {
                val ni = ifaces.nextElement()
                if (!ni.isUp || ni.isLoopback) continue
                for (ia in ni.interfaceAddresses) {
                    val bcast = ia.broadcast
                    if (bcast is Inet4Address) {
                        out.add(bcast)
                    }
                }
            }
        }
        return out.toList()
    }

    internal fun parseReply(raw: String, senderIp: String): DiscoveredPc? {
        return try {
            val obj = Json.parseToJsonElement(raw).jsonObject
            if (obj["type"]?.jsonPrimitive?.content != "daymark_pc") return null
            val port = obj["port"]?.jsonPrimitive?.intOrNull ?: 18689
            // 若探测来自模拟器网关 10.0.2.2，保留 senderIp（保证模拟器可直连宿主机）
            val advertisedIp = obj["ip"]?.jsonPrimitive?.content.orEmpty()
            val usableIp = if (senderIp == "10.0.2.2") senderIp else advertisedIp.ifBlank { senderIp }
            if (usableIp.isBlank() || port <= 0) return null
            DiscoveredPc(
                pcId = obj["pc_id"]?.jsonPrimitive?.content.orEmpty(),
                pcName = obj["pc_name"]?.jsonPrimitive?.content.orEmpty().ifBlank { "日迹电脑" },
                ip = usableIp,
                port = port,
                version = obj["version"]?.jsonPrimitive?.content.orEmpty(),
            )
        } catch (_: Exception) {
            null
        }
    }
}
