package com.daymark.companion.data.remote

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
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
import java.net.SocketTimeoutException

/**
 * 局域网 UDP 18688 自动发现探测器。
 * 同时探测：
 * 1) 绑定到 Wi-Fi / 有线网络接口发送子网广播与 255.255.255.255（避免被双卡流量或 VPN 路由劫走）
 * 2) 未绑定兜底 socket 发送 10.0.2.2（MuMu / Android 模拟器访问宿主电脑的默认网关地址）
 * 3) 2.6 秒窗口内分 3 轮发送探测包，降低 Wi-Fi 广播丢包导致的漏发现
 */
object LanDiscovery {
    private const val TAG = "LanDiscovery"
    const val DEFAULT_DISCOVERY_PORT = 18688
    private val PROBE_BYTES = """{"type":"daymark_discover"}""".toByteArray(Charsets.UTF_8)
    private val BURST_OFFSETS_MS = longArrayOf(0L, 450L, 950L)

    suspend fun discover(
        context: Context,
        discoveryPort: Int = DEFAULT_DISCOVERY_PORT,
        timeoutMs: Int = 2600,
    ): List<DiscoveredPc> = withContext(Dispatchers.IO) {
        val found = LinkedHashMap<String, DiscoveredPc>()
        val channels = mutableListOf<Pair<DatagramSocket, List<InetAddress>>>()
        try {
            var boundLanSockets = 0
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager
            if (cm != null) {
                val wifiOrEthNetworks = cm.allNetworks.filter { net ->
                    val caps = cm.getNetworkCapabilities(net)
                    caps != null && (
                        caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
                            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
                        )
                }
                for (net in wifiOrEthNetworks) {
                    val targets = subnetBroadcasts(cm, net) + InetAddress.getByName("255.255.255.255")
                    runCatching {
                        val s = DatagramSocket()
                        net.bindSocket(s)
                        s.broadcast = true
                        s.soTimeout = 80
                        channels.add(s to targets.distinct())
                        boundLanSockets++
                    }.onFailure {
                        Log.d(TAG, "Wi-Fi 网络绑定探测 socket 跳过: ${it.message}")
                    }
                }
            }

            val fallbackTargets = linkedSetOf<InetAddress>(
                InetAddress.getByName("10.0.2.2"),
            )
            if (boundLanSockets == 0) {
                fallbackTargets.add(InetAddress.getByName("255.255.255.255"))
            }
            runCatching {
                val s = DatagramSocket()
                s.broadcast = true
                s.soTimeout = 80
                channels.add(s to fallbackTargets.toList())
            }.onFailure {
                Log.d(TAG, "兜底探测 socket 创建失败: ${it.message}")
            }

            val startAt = System.currentTimeMillis()
            val deadline = startAt + timeoutMs
            var burstIdx = 0
            val recvBuf = ByteArray(2048)
            while (System.currentTimeMillis() < deadline) {
                val elapsed = System.currentTimeMillis() - startAt
                while (burstIdx < BURST_OFFSETS_MS.size && elapsed >= BURST_OFFSETS_MS[burstIdx]) {
                    for ((s, targets) in channels) {
                        for (addr in targets) {
                            try {
                                s.send(DatagramPacket(PROBE_BYTES, PROBE_BYTES.size, addr, discoveryPort))
                            } catch (e: Exception) {
                                Log.d(TAG, "向 ${addr.hostAddress} 发送探测跳过: ${e.message}")
                            }
                        }
                    }
                    burstIdx++
                }

                for ((s, _) in channels) {
                    try {
                        val packet = DatagramPacket(recvBuf, recvBuf.size)
                        s.receive(packet)
                        val raw = String(packet.data, 0, packet.length, Charsets.UTF_8).trim()
                        parseReply(raw, packet.address?.hostAddress.orEmpty())?.let { pc ->
                            val key = pc.pcId.ifBlank { "${pc.ip}:${pc.port}" }
                            found[key] = pc
                        }
                    } catch (_: SocketTimeoutException) {
                        continue
                    } catch (e: Exception) {
                        Log.d(TAG, "UDP 发现收包跳过: ${e.message}")
                    }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "局域网 UDP 自动发现异常", e)
        } finally {
            for ((s, _) in channels) {
                runCatching { s.close() }
            }
        }
        found.values.toList()
    }

    private fun subnetBroadcasts(cm: ConnectivityManager, net: Network): List<InetAddress> {
        val out = LinkedHashSet<InetAddress>()
        val lp = cm.getLinkProperties(net) ?: return emptyList()
        for (la in lp.linkAddresses) {
            val addr = la.address
            if (addr is Inet4Address) {
                subnetBroadcastIp(addr.hostAddress.orEmpty(), la.prefixLength)?.let { ip ->
                    runCatching { out.add(InetAddress.getByName(ip)) }
                }
            }
        }
        return out.toList()
    }

    internal fun subnetBroadcastIp(ip: String, prefixLength: Int): String? {
        val parts = ip.split(".")
        if (parts.size != 4 || prefixLength !in 0..32) return null
        val ints = parts.map { it.toIntOrNull()?.takeIf { n -> n in 0..255 } ?: return null }
        val raw = (ints[0] shl 24) or (ints[1] shl 16) or (ints[2] shl 8) or ints[3]
        val mask = if (prefixLength == 0) 0 else (-1 shl (32 - prefixLength))
        val bcast = raw or mask.inv()
        return "${bcast ushr 24 and 0xFF}.${bcast ushr 16 and 0xFF}.${bcast ushr 8 and 0xFF}.${bcast and 0xFF}"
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
