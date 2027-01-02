package com.daymark.companion

import com.daymark.companion.data.crypto.Signer
import com.daymark.companion.data.remote.LanDiscovery
import com.daymark.companion.data.remote.SseLineParser
import com.daymark.companion.data.remote.WolSender
import com.daymark.companion.domain.model.PairedPc
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.MdBlock
import com.daymark.companion.ui.components.parseMarkdownBlocks
import com.daymark.companion.ui.pair.PairingQrParser
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

/** 核心协议、签名、多端点、发现解析与列表数据格式化 JVM 单元测试。 */
class CompanionCoreTest {

    @Test
    fun signerMatchesKnownHmacVector() {
        val bodyHash = Signer.sha256Hex("hello".toByteArray(Charsets.UTF_8))
        assertEquals("2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824", bodyHash)

        val sig = Signer.sign(
            secret = "test_secret_key",
            method = "POST",
            rawPath = "/mobile/v1/todos?view=today",
            tsSec = 1700000000L,
            nonce = "abc123456789",
            bodySha256 = bodyHash,
        )
        assertEquals(64, sig.length)
        val sig2 = Signer.sign(
            secret = "test_secret_key",
            method = "post",
            rawPath = "/mobile/v1/todos?view=today",
            tsSec = 1700000000L,
            nonce = "abc123456789",
            bodySha256 = bodyHash.uppercase(),
        )
        assertEquals(sig, sig2)
    }

    @Test
    fun pairingQrParserValidatesPayloads() {
        val valid = PairingQrParser.parse(
            """{"v":1,"host":"192.168.1.84","port":18689,"code":"123456","pc_name":"MyPC","pc_id":"abc"}"""
        )
        assertNotNull(valid)
        assertEquals("192.168.1.84", valid!!.host)
        assertEquals(18689, valid.port)
        assertEquals("123456", valid.code)

        assertNull(PairingQrParser.parse("https://example.com"))
        assertNull(PairingQrParser.parse("""{"host":"192.168.1.84","port":18689,"code":"123"}"""))
        assertNull(PairingQrParser.parse("""{"host":"","port":18689,"code":"123456"}"""))
    }

    @Test
    fun candidateBaseUrlsOrderLanBeforeRemoteAndDeduplicate() {
        val pc = PairedPc(
            pcId = "pc1",
            pcName = "WorkPC",
            deviceId = "m_1",
            deviceSecret = "sec",
            lanHost = "192.168.1.84",
            lanPort = 18689,
            remoteBaseUrl = "https://daymark.example.com/",
        )
        assertEquals(
            listOf("http://192.168.1.84:18689", "https://daymark.example.com"),
            pc.candidateBaseUrls(),
        )
    }

    @Test
    fun lanDiscoveryKeepsEmulatorGatewayWhenFrom10022() {
        val raw = """{"type":"daymark_pc","v":1,"pc_id":"p1","pc_name":"DevPC","ip":"192.168.1.84","port":18689,"version":"2.7.1"}"""
        val emu = LanDiscovery.parseReply(raw, "10.0.2.2")
        assertNotNull(emu)
        assertEquals("10.0.2.2", emu!!.ip)

        val lan = LanDiscovery.parseReply(raw, "192.168.1.84")
        assertNotNull(lan)
        assertEquals("192.168.1.84", lan!!.ip)
    }

    @Test
    fun subnetBroadcastComputesIpv4Masks() {
        assertEquals("192.168.1.255", LanDiscovery.subnetBroadcastIp("192.168.1.185", 24))
        assertEquals("192.168.1.127", LanDiscovery.subnetBroadcastIp("192.168.1.5", 25))
        assertEquals("10.0.255.255", LanDiscovery.subnetBroadcastIp("10.0.0.3", 16))
        assertEquals(null, LanDiscovery.subnetBroadcastIp("bad-ip", 24))
    }

    @Test
    fun distinctBodyDeduplicatesDuplicateTitleAndBody() {
        assertEquals("", Formatters.distinctBody("发士大夫", "发士大夫"))
        assertEquals("", Formatters.distinctBody("灵感记录…", "灵感记录"))
        assertEquals("正文补充信息", Formatters.distinctBody("标题", "正文补充信息"))
        assertEquals(
            "文件：photo.png",
            Formatters.distinctBody("手机传来：photo.png", """D:\软件\Vigil\data\mobile-inbox\2027-01-02\photo.png"""),
        )
    }

    @Test
    fun stripMarkdownSnippetCleansSyntaxMarkers() {
        val cleaned = Formatters.stripMarkdownSnippet("## 今日进展\n- 完成 `UI` 重构\n**验证通过**")
        assertEquals("今日进展 · 完成 UI 重构 · 验证通过", cleaned)
    }

    @Test
    fun wolSenderBuildsStandard102ByteMagicPacket() {
        assertEquals("34:5A:60:E4:00:19", WolSender.normalizeMac("34-5a-60-e4-00-19"))
        assertEquals("", WolSender.normalizeMac("00:00:00:00:00:00"))
        assertEquals("", WolSender.normalizeMac("FF:FF:FF:FF:FF:FF"))
        assertEquals("", WolSender.normalizeMac("bad-mac"))

        val pkt = WolSender.buildMagicPacket("34:5A:60:E4:00:19")
        assertNotNull(pkt)
        assertEquals(102, pkt!!.size)
        for (i in 0 until 6) {
            assertEquals(0xFF.toByte(), pkt[i])
        }
        assertEquals(0x34.toByte(), pkt[6])
        assertEquals(0x19.toByte(), pkt[11])
        assertEquals(0x34.toByte(), pkt[96])
        assertEquals(0x19.toByte(), pkt[101])
        assertNull(WolSender.buildMagicPacket("invalid"))
    }

    @Test
    fun sseLineParserHandlesCommentsMultilineAndEvents() {
        val parser = SseLineParser()
        assertNull(parser.feedLine(": ping"))
        assertNull(parser.feedLine(""))

        assertNull(parser.feedLine("id: 7"))
        assertNull(parser.feedLine("event: change"))
        assertNull(parser.feedLine("""data: {"domains":["clipboard"]}"""))
        val ev1 = parser.feedLine("")
        assertNotNull(ev1)
        assertEquals("7", ev1!!.id)
        assertEquals("change", ev1.event)
        assertEquals("""{"domains":["clipboard"]}""", ev1.data)

        // 支持 CRLF 与多行 data 拼接
        assertNull(parser.feedLine("event: delta\r"))
        assertNull(parser.feedLine("data: line1\r"))
        assertNull(parser.feedLine("data: line2\r"))
        val ev2 = parser.feedLine("\r")
        assertNotNull(ev2)
        assertEquals("delta", ev2!!.event)
        assertEquals("line1\nline2", ev2.data)

        // EOF 无尾空行时 flush 吐出残帧
        assertNull(parser.feedLine("event: done"))
        assertNull(parser.feedLine("""data: {"done":true}"""))
        val ev3 = parser.flush()
        assertNotNull(ev3)
        assertEquals("done", ev3!!.event)
        assertEquals("""{"done":true}""", ev3.data)
    }

    @Test
    fun markdownParserRecognizesInlineImagesAndTables() {
        val md = """
            # 笔记标题
            ![架构图](/api/notes/file/${"a".repeat(64)})
            | 列A | 列B |
            | --- | --- |
            | 1 | 2 |
        """.trimIndent()
        val blocks = parseMarkdownBlocks(md)
        assertEquals(3, blocks.size)
        val img = blocks[1] as MdBlock.Image
        assertEquals("架构图", img.alt)
        assertEquals("/api/notes/file/${"a".repeat(64)}", img.url)
        val tbl = blocks[2] as MdBlock.Table
        assertEquals(listOf("列A", "列B"), tbl.headers)
        assertEquals(1, tbl.rows.size)
    }
}
