package com.daymark.companion.data.remote

import android.content.ContentValues
import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import android.provider.OpenableColumns
import android.util.LruCache
import android.webkit.MimeTypeMap
import androidx.core.content.FileProvider
import com.daymark.companion.BuildConfig
import com.daymark.companion.data.crypto.Signer
import com.daymark.companion.domain.model.AiAskResponse
import com.daymark.companion.domain.model.AiChatMessage
import com.daymark.companion.domain.model.AiChatSession
import com.daymark.companion.domain.model.AiCitation
import com.daymark.companion.domain.model.AiExecItemResult
import com.daymark.companion.domain.model.AiExecOutcome
import com.daymark.companion.domain.model.AiPollResult
import com.daymark.companion.domain.model.AiProposal
import com.daymark.companion.domain.model.AiToolEvent
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.AutoRunSummary
import com.daymark.companion.domain.model.AutoTaskItem
import com.daymark.companion.domain.model.BrowseEntry
import com.daymark.companion.domain.model.BrowseListing
import com.daymark.companion.domain.model.BrowseRoot
import com.daymark.companion.domain.model.BrowseTextPreview
import com.daymark.companion.domain.model.ClipboardEntry
import com.daymark.companion.domain.model.ConnectionSnapshot
import com.daymark.companion.domain.model.CountdownItem
import com.daymark.companion.domain.model.DailyEntry
import com.daymark.companion.domain.model.DashboardAlert
import com.daymark.companion.domain.model.DashboardSnapshot
import com.daymark.companion.domain.model.DevicePermissions
import com.daymark.companion.domain.model.DevlogEntry
import com.daymark.companion.domain.model.HomeSnapshot
import com.daymark.companion.domain.model.InboxItem
import com.daymark.companion.domain.model.MediaTaskStatusItem
import com.daymark.companion.domain.model.MediaTasksSummary
import com.daymark.companion.domain.model.MonitorStatusItem
import com.daymark.companion.domain.model.MonitorsSummary
import com.daymark.companion.domain.model.NoteDetail
import com.daymark.companion.domain.model.NoteFolder
import com.daymark.companion.domain.model.NoteSummary
import com.daymark.companion.domain.model.NotesPageResult
import com.daymark.companion.domain.model.OcrResult
import com.daymark.companion.domain.model.PageResult
import com.daymark.companion.domain.model.PairedPc
import com.daymark.companion.domain.model.PcSysInfo
import com.daymark.companion.domain.model.RemoteAction
import com.daymark.companion.domain.model.ScreenPreview
import com.daymark.companion.domain.model.SharedFileItem
import com.daymark.companion.domain.model.TodoFilter
import com.daymark.companion.domain.model.TodoItem
import com.daymark.companion.domain.model.TotpAccountItem
import com.daymark.companion.domain.model.TotpCodeResult
import com.daymark.companion.domain.model.TotpListResult
import com.daymark.companion.domain.model.VoiceTriageResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import okhttp3.Call
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okio.BufferedSink
import okio.source
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.OutputStream
import java.net.URLEncoder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

/**
 * 电脑伴侣 HTTP 传输层：
 * - 自动签名（HMAC-SHA256 + Nonce + Ts + BodySHA256）
 * - 多端点故障自动切换（主局域网地址 800ms 快探 → 备用远程地址）
 * - 流式上传（带实时进度/速率/可取消）与 HTTP Range 断点下载
 */
class CompanionApi(private val context: Context) {
    private val json = Json { ignoreUnknownKeys = true }
    private val jsonMediaType = "application/json; charset=utf-8".toMediaType()

    private val probeClient = OkHttpClient.Builder()
        .connectTimeout(900, TimeUnit.MILLISECONDS)
        .readTimeout(1500, TimeUnit.MILLISECONDS)
        .build()

    private val apiClient = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    private val transferClient = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(10, TimeUnit.MINUTES)
        .writeTimeout(10, TimeUnit.MINUTES)
        .build()

    private val sseClient = OkHttpClient.Builder()
        .connectTimeout(6, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .build()

    private val activeEndpoints = ConcurrentHashMap<String, String>()
    private val activeEndpointAt = ConcurrentHashMap<String, Long>()

    // 笔记图片内存 LRU 缓存（上限 24MB，避免重复拉取与大图 OOM）
    private val noteImageCache = object : LruCache<String, Bitmap>(24 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.allocationByteCount
    }

    // 授权目录图片缩略图/预览图内存 LRU 缓存（上限 32MB，百图流畅滚动零闪烁）
    private val browseImageCache = object : LruCache<String, Bitmap>(32 * 1024 * 1024) {
        override fun sizeOf(key: String, value: Bitmap): Int = value.allocationByteCount
    }

    private fun markEndpointWarm(pcId: String, base: String) {
        activeEndpoints[pcId] = base
        activeEndpointAt[pcId] = System.currentTimeMillis()
    }

    // ---------- 配对与探活 ----------

    suspend fun ping(baseUrl: String): AppResult<Pair<Int, JsonObject>> = withContext(Dispatchers.IO) {
        val clean = baseUrl.trim().trimEnd('/')
        val t0 = System.nanoTime()
        val req = Request.Builder().url("$clean/mobile/v1/ping").get().build()
        try {
            probeClient.newCall(req).execute().use { resp ->
                val ms = ((System.nanoTime() - t0) / 1_000_000L).toInt().coerceAtLeast(1)
                val txt = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@withContext parseError(resp.code, txt)
                }
                AppResult.Success(ms to json.parseToJsonElement(txt).jsonObject)
            }
        } catch (e: IOException) {
            AppResult.Failure("NETWORK_ERROR", "无法连接电脑（${e.message ?: "网络不可达"}）", isNetworkError = true)
        } catch (e: Exception) {
            AppResult.Failure("PARSE_ERROR", "响应解析失败：${e.message}")
        }
    }

    suspend fun pair(
        host: String,
        port: Int,
        code: String,
        deviceName: String,
        deviceModel: String,
    ): AppResult<PairedPc> = withContext(Dispatchers.IO) {
        val baseUrl = "http://${host.trim()}:$port"
        val bodyStr = buildJsonObject {
            put("code", code.trim())
            put("device_name", deviceName.ifBlank { Build.MODEL ?: "Android 手机" })
            put("device_model", deviceModel.ifBlank { "${Build.MANUFACTURER} ${Build.MODEL}" })
            put("app_version", BuildConfig.VERSION_NAME)
        }.toString()
        val req = Request.Builder()
            .url("$baseUrl/mobile/v1/pair")
            .post(bodyStr.toRequestBody(jsonMediaType))
            .build()
        try {
            apiClient.newCall(req).execute().use { resp ->
                val txt = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) return@withContext parseError(resp.code, txt)
                val obj = json.parseToJsonElement(txt).jsonObject
                val pc = PairedPc(
                    pcId = obj.str("pc_id").ifBlank { "$host:$port" },
                    pcName = obj.str("pc_name").ifBlank { "日迹电脑" },
                    deviceId = obj.str("device_id"),
                    deviceSecret = obj.str("device_secret"),
                    lanHost = host.trim(),
                    lanPort = port,
                    wolMac = WolSender.normalizeMac(obj.str("wol_mac")),
                    permissions = parsePermissions(obj["permissions"]?.jsonObject),
                )
                activeEndpoints[pc.pcId] = baseUrl
                AppResult.Success(pc)
            }
        } catch (e: IOException) {
            AppResult.Failure("NETWORK_ERROR", "连接电脑失败，请确认与电脑在同一局域网且防火墙已放行", isNetworkError = true)
        } catch (e: Exception) {
            AppResult.Failure("PAIR_ERROR", "配对异常：${e.message}")
        }
    }

    // ---------- 状态与多端点切换 ----------

    suspend fun fetchStatus(pc: PairedPc): AppResult<ConnectionSnapshot> {
        val t0 = System.nanoTime()
        val res = signedJsonCall(pc, "GET", "/mobile/v1/status", null)
        val latency = ((System.nanoTime() - t0) / 1_000_000L).toInt().coerceAtLeast(1)
        return when (res) {
            is AppResult.Failure -> res
            is AppResult.Success -> {
                val obj = res.data
                val stats = obj["stats"]?.jsonObject
                val ep = activeEndpoints[pc.pcId] ?: pc.lanBaseUrl
                AppResult.Success(
                    ConnectionSnapshot(
                        online = true,
                        latencyMs = latency,
                        activeEndpoint = ep,
                        usingRemote = ep != pc.lanBaseUrl,
                        pcName = obj.str("pc_name").ifBlank { pc.pcName },
                        version = obj.str("version"),
                        wolMac = WolSender.normalizeMac(obj.str("wol_mac")),
                        permissions = parsePermissions(obj["permissions"]?.jsonObject),
                        todoToday = stats?.int("todo_today") ?: 0,
                        todoOverdue = stats?.int("todo_overdue") ?: 0,
                        inboxPending = stats?.int("inbox_pending") ?: 0,
                        sharedCount = stats?.int("shared_count") ?: 0,
                    )
                )
            }
        }
    }

    // ---------- 文件清单 / 上传 / 下载 ----------

    suspend fun fetchSharedFiles(pc: PairedPc): AppResult<List<SharedFileItem>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/files/shared", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val list = r.data["files"]?.jsonArray?.mapNotNull { el ->
                    val o = el.jsonObject
                    SharedFileItem(
                        index = o.int("i"),
                        name = o.str("n"),
                        size = o.long("s"),
                    )
                } ?: emptyList()
                AppResult.Success(list)
            }
        }
    }

    suspend fun uploadUri(
        pc: PairedPc,
        uri: Uri,
        nextAction: String = "inbox",
        source: String = "app",
        batchId: String = "",
        batchTotal: Int = 1,
        onCallReady: ((Call) -> Unit)? = null,
        onProgress: (transferred: Long, total: Long, speedBps: Long) -> Unit,
    ): AppResult<String> = withContext(Dispatchers.IO) {
        val meta = queryUriMeta(uri)
        val ticketBody = buildJsonObject {
            put("filename", meta.name)
            put("size", meta.size)
            put("next_action", nextAction)
            put("source", source)
            if (batchId.isNotBlank()) put("batch_id", batchId)
            if (batchTotal > 1) put("batch_total", batchTotal)
        }.toString()
        val ticketRes = signedJsonCall(pc, "POST", "/mobile/v1/files/upload-ticket", ticketBody)
        if (ticketRes is AppResult.Failure) return@withContext ticketRes
        val ticket = (ticketRes as AppResult.Success).data.str("ticket")
        if (ticket.isBlank()) {
            return@withContext AppResult.Failure("INVALID_TICKET", "未能获取上传票据")
        }

        val baseUrl = activeEndpoints[pc.pcId] ?: pc.lanBaseUrl
        val streamBody = object : RequestBody() {
            override fun contentType(): MediaType = meta.mime.toMediaType()
            override fun contentLength(): Long = if (meta.size > 0L) meta.size else -1L
            override fun writeTo(sink: BufferedSink) {
                val input = context.contentResolver.openInputStream(uri)
                    ?: throw IOException("无法读取所选文件")
                val tStart = System.nanoTime()
                var sent = 0L
                var lastReport = 0L
                val buf = ByteArray(64 * 1024)
                input.use { stream ->
                    while (true) {
                        val n = stream.read(buf)
                        if (n <= 0) break
                        sink.write(buf, 0, n)
                        sent += n
                        val now = System.nanoTime()
                        if (now - lastReport > 120_000_000L || sent == meta.size) {
                            lastReport = now
                            val elapsedSec = ((now - tStart) / 1e9).coerceAtLeast(0.05)
                            onProgress(sent, meta.size.coerceAtLeast(sent), (sent / elapsedSec).toLong())
                        }
                    }
                }
                val elapsedSec = ((System.nanoTime() - tStart) / 1e9).coerceAtLeast(0.05)
                onProgress(sent, meta.size.coerceAtLeast(sent), (sent / elapsedSec).toLong())
            }
        }

        val multipart = MultipartBody.Builder()
            .setType(MultipartBody.FORM)
            .addFormDataPart("file", meta.name, streamBody)
            .build()

        val req = Request.Builder()
            .url("$baseUrl/mobile/v1/files/upload")
            .header("X-Daymark-Ticket", ticket)
            .post(multipart)
            .build()

        val call = transferClient.newCall(req)
        onCallReady?.invoke(call)
        try {
            call.execute().use { resp ->
                val txt = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) return@withContext parseError(resp.code, txt)
                AppResult.Success(meta.name)
            }
        } catch (e: IOException) {
            if (call.isCanceled()) {
                AppResult.Failure("CANCELLED", "已取消上传")
            } else {
                AppResult.Failure("UPLOAD_FAILED", "上传中断：${e.message ?: "连接断开"}", isNetworkError = true)
            }
        }
    }

    suspend fun downloadSharedFile(
        pc: PairedPc,
        item: SharedFileItem,
        onCallReady: ((Call) -> Unit)? = null,
        onProgress: (transferred: Long, total: Long, speedBps: Long) -> Unit,
    ): AppResult<String> = streamDownload(
        pc = pc,
        rawPath = "/mobile/v1/files/download/${item.index}",
        fileName = item.name,
        expectedSize = item.size,
        onCallReady = onCallReady,
        onProgress = onProgress,
    )

    suspend fun downloadBrowseFile(
        pc: PairedPc,
        rootId: String,
        rel: String,
        fileName: String,
        expectedSize: Long,
        onCallReady: ((Call) -> Unit)? = null,
        onProgress: (transferred: Long, total: Long, speedBps: Long) -> Unit,
    ): AppResult<String> {
        val qs = "root=${URLEncoder.encode(rootId.trim(), "UTF-8")}&rel=${URLEncoder.encode(rel.trim(), "UTF-8")}"
        return streamDownload(
            pc = pc,
            rawPath = "/mobile/v1/browse/download?$qs",
            fileName = fileName,
            expectedSize = expectedSize,
            onCallReady = onCallReady,
            onProgress = onProgress,
        )
    }

    private suspend fun streamDownload(
        pc: PairedPc,
        rawPath: String,
        fileName: String,
        expectedSize: Long,
        onCallReady: ((Call) -> Unit)? = null,
        onProgress: (transferred: Long, total: Long, speedBps: Long) -> Unit,
    ): AppResult<String> = withContext(Dispatchers.IO) {
        val baseUrl = resolveEndpoint(pc)
            ?: return@withContext AppResult.Failure("NETWORK_ERROR", "电脑当前不可达", isNetworkError = true)

        val partDir = File(context.cacheDir, "dl_parts").apply { mkdirs() }
        pruneStaleParts(partDir)
        val partKey = Signer.sha256Hex("${pc.pcId}|$rawPath|$expectedSize".toByteArray(Charsets.UTF_8)).take(24)
        val partFile = File(partDir, "$partKey.part")

        var attempt = 0
        while (attempt < 2) {
            attempt++
            val existingBytes = if (partFile.isFile && expectedSize > 0L && partFile.length() in 1L until expectedSize) {
                partFile.length()
            } else {
                if (partFile.isFile && (expectedSize <= 0L || partFile.length() >= expectedSize)) {
                    runCatching { partFile.delete() }
                }
                0L
            }

            val unsignedReq = Request.Builder().url("$baseUrl$rawPath").get().build()
            val wirePath = unsignedReq.url.encodedPath + (unsignedReq.url.encodedQuery?.let { "?$it" } ?: "")
            val reqBuilder = unsignedReq.newBuilder()
            if (existingBytes > 0L) {
                reqBuilder.header("Range", "bytes=$existingBytes-")
            }
            attachSignature(reqBuilder, pc, "GET", wirePath, ByteArray(0))
            val call = transferClient.newCall(reqBuilder.build())
            onCallReady?.invoke(call)

            try {
                call.execute().use { resp ->
                    // 416 表示远端文件已变化或本地分片越界：清掉旧 .part 重试一次全量下载
                    if (resp.code == 416 && existingBytes > 0L && attempt == 1) {
                        runCatching { partFile.delete() }
                        return@use
                    }
                    if (!resp.isSuccessful && resp.code != 206) {
                        return@withContext parseError(resp.code, resp.body?.string().orEmpty())
                    }
                    val body = resp.body ?: return@withContext AppResult.Failure("EMPTY_BODY", "下载内容为空")
                    val isPartial = resp.code == 206 && existingBytes > 0L
                    val baseOffset = if (isPartial) existingBytes else 0L
                    val remainingLen = body.contentLength().takeIf { it > 0L } ?: 0L
                    val total = when {
                        isPartial && remainingLen > 0L -> baseOffset + remainingLen
                        !isPartial && remainingLen > 0L -> remainingLen
                        else -> expectedSize
                    }

                    var written = baseOffset
                    val tStart = System.nanoTime()
                    var lastReport = 0L
                    if (written > 0L) {
                        onProgress(written, total.coerceAtLeast(written), 0L)
                    }
                    FileOutputStream(partFile, isPartial).use { out ->
                        val buf = ByteArray(64 * 1024)
                        body.byteStream().use { inp ->
                            while (true) {
                                val n = inp.read(buf)
                                if (n <= 0) break
                                out.write(buf, 0, n)
                                written += n
                                val now = System.nanoTime()
                                if (now - lastReport > 120_000_000L || (total > 0L && written >= total)) {
                                    lastReport = now
                                    val elapsed = ((now - tStart) / 1e9).coerceAtLeast(0.05)
                                    val delta = (written - baseOffset).coerceAtLeast(0L)
                                    onProgress(written, total.coerceAtLeast(written), (delta / elapsed).toLong())
                                }
                            }
                        }
                    }

                    // 全部接收完毕后原子写入系统 Download/Daymark 并清理临时 .part
                    val dest = openDownloadDestination(fileName)
                    try {
                        dest.outputStream.use { finalOut ->
                            partFile.inputStream().use { partIn ->
                                partIn.copyTo(finalOut, 64 * 1024)
                            }
                        }
                        dest.onComplete()
                        runCatching { partFile.delete() }
                        val elapsed = ((System.nanoTime() - tStart) / 1e9).coerceAtLeast(0.05)
                        val delta = (written - baseOffset).coerceAtLeast(0L)
                        onProgress(written, total.coerceAtLeast(written), (delta / elapsed).toLong())
                        return@withContext AppResult.Success(dest.displayUri)
                    } catch (e: Exception) {
                        dest.onAbort()
                        throw e
                    }
                }
            } catch (e: IOException) {
                if (call.isCanceled()) {
                    // 取消时保留 .part，方便用户稍后点击重试从断点续传
                    return@withContext AppResult.Failure("CANCELLED", "已暂停下载（再次点击可续传）")
                } else {
                    return@withContext AppResult.Failure("DOWNLOAD_FAILED", "下载中断（已保留断点，点击重试续传）：${e.message ?: "连接断开"}", isNetworkError = true)
                }
            } catch (e: Exception) {
                return@withContext AppResult.Failure("DOWNLOAD_FAILED", "保存下载文件失败：${e.message ?: "存储写入异常"}")
            }
        }
        AppResult.Failure("DOWNLOAD_FAILED", "下载失败，请重试")
    }

    private fun pruneStaleParts(partDir: File) {
        val cutoff = System.currentTimeMillis() - 24L * 3600L * 1000L
        partDir.listFiles()?.forEach { f ->
            if (f.isFile && f.name.endsWith(".part") && f.lastModified() < cutoff) {
                runCatching { f.delete() }
            }
        }
    }

    // ---------- 剪贴板 & 打开链接 & OCR ----------

    suspend fun fetchClipboard(pc: PairedPc): AppResult<List<ClipboardEntry>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/clipboard", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val items = r.data["items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    ClipboardEntry(text = o.str("text"), preview = o.str("preview"))
                } ?: emptyList()
                AppResult.Success(items)
            }
        }
    }

    suspend fun pushClipboard(pc: PairedPc, text: String): AppResult<String> {
        val body = buildJsonObject { put("text", text) }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/clipboard", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(r.data.str("message").ifBlank { "已发送到电脑剪贴板" })
        }
    }

    suspend fun openUrlOnPc(pc: PairedPc, url: String): AppResult<String> {
        val body = buildJsonObject { put("url", url) }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/open-url", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(r.data.str("message").ifBlank { "已在电脑浏览器打开" })
        }
    }

    suspend fun runOcr(
        pc: PairedPc,
        imageBase64: String,
        translate: Boolean = false,
        target: String = "none",
    ): AppResult<OcrResult> {
        val body = buildJsonObject {
            put("image", imageBase64)
            put("translate", translate)
            put("target", target)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/ocr", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(
                OcrResult(
                    text = r.data.str("text"),
                    translated = r.data.str("translated"),
                    translateError = r.data.str("translate_error"),
                    engine = r.data.str("engine"),
                    savedTarget = r.data.str("saved_target"),
                )
            )
        }
    }

    // ---------- 待办 / 收件箱 / 日报 / 开发日志 ----------

    suspend fun fetchTodos(
        pc: PairedPc,
        filter: TodoFilter,
        query: String = "",
        limit: Int = 20,
        offset: Int = 0,
    ): AppResult<PageResult<TodoItem>> {
        val qs = buildString {
            append("view=${filter.apiValue}&limit=$limit&offset=$offset")
            if (query.isNotBlank()) {
                append("&q=${URLEncoder.encode(query.trim(), "UTF-8")}")
            }
        }
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/todos?$qs", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val items = r.data["items"]?.jsonArray?.map { parseTodo(it.jsonObject) } ?: emptyList()
                val hasMore = r.data.optBool("has_more") ?: (items.size >= limit)
                val total = r.data.optInt("total")
                AppResult.Success(PageResult(items = items, hasMore = hasMore, total = total))
            }
        }
    }

    suspend fun createTodo(
        pc: PairedPc,
        title: String,
        notes: String = "",
        priority: Int? = null,
        tags: List<String> = emptyList(),
        dueAt: Long? = null,
        clientId: String = "",
    ): AppResult<TodoItem> {
        val body = buildJsonObject {
            put("title", title)
            if (notes.isNotBlank()) put("notes", notes)
            if (priority != null) put("priority", priority)
            if (tags.isNotEmpty()) put("tags", tags.joinToString(","))
            if (dueAt != null) put("due_at", dueAt)
            if (clientId.isNotBlank()) put("client_id", clientId)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/todos", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val itemObj = r.data["item"]?.jsonObject
                    ?: return AppResult.Failure("PARSE_ERROR", "返回待办数据缺失")
                AppResult.Success(parseTodo(itemObj))
            }
        }
    }

    suspend fun toggleTodo(pc: PairedPc, todoId: Long): AppResult<TodoItem> {
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/todos/$todoId/toggle", "{}")) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val itemObj = r.data["item"]?.jsonObject
                    ?: return AppResult.Failure("PARSE_ERROR", "返回待办数据缺失")
                AppResult.Success(parseTodo(itemObj))
            }
        }
    }

    suspend fun fetchInbox(
        pc: PairedPc,
        state: String = "pending",
        query: String = "",
        limit: Int = 20,
        offset: Int = 0,
    ): AppResult<PageResult<InboxItem>> {
        val qs = buildString {
            append("state=$state&limit=$limit&offset=$offset")
            if (query.isNotBlank()) append("&q=${URLEncoder.encode(query.trim(), "UTF-8")}")
        }
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/inbox?$qs", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val list = r.data["items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    InboxItem(
                        id = o.str("id"),
                        title = o.str("title"),
                        body = o.str("body").ifBlank { o.str("preview") },
                        source = o.str("source"),
                        state = o.str("state"),
                        createdAt = o.long("created_at"),
                    )
                } ?: emptyList()
                val total = r.data.optInt("total")
                val hasMore = r.data.optBool("has_more")
                    ?: (if (total != null) offset + list.size < total else list.size >= limit)
                AppResult.Success(PageResult(items = list, hasMore = hasMore, total = total))
            }
        }
    }

    suspend fun createInbox(
        pc: PairedPc,
        title: String,
        text: String,
        clientId: String = "",
    ): AppResult<InboxItem> {
        val body = buildJsonObject {
            put("title", title)
            put("text", text)
            put("source", "mshare")
            if (clientId.isNotBlank()) put("client_id", clientId)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/inbox", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val o = r.data["item"]?.jsonObject
                    ?: return AppResult.Failure("PARSE_ERROR", "返回收件数据缺失")
                AppResult.Success(
                    InboxItem(
                        id = o.str("id"),
                        title = o.str("title"),
                        body = o.str("body").ifBlank { o.str("preview") },
                        source = o.str("source"),
                        state = o.str("state"),
                        createdAt = o.long("created_at"),
                    )
                )
            }
        }
    }

    suspend fun inboxAction(pc: PairedPc, itemId: String, action: String): AppResult<String> {
        val body = buildJsonObject { put("action", action) }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/inbox/$itemId/action", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(action)
        }
    }

    suspend fun fetchDailyEntries(pc: PairedPc, day: String = ""): AppResult<List<DailyEntry>> {
        val qs = if (day.isNotBlank()) "?day=${URLEncoder.encode(day.trim(), "UTF-8")}" else ""
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/daily$qs", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) AppResult.Success(emptyList()) else r
            }
            is AppResult.Success -> {
                val list = r.data["entries"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    DailyEntry(
                        id = o.long("id"),
                        day = o.str("day"),
                        title = o.str("title"),
                        content = o.str("content"),
                        source = o.str("source"),
                        createdAt = o.long("created_at"),
                    )
                } ?: emptyList()
                AppResult.Success(list)
            }
        }
    }

    suspend fun createDaily(
        pc: PairedPc,
        content: String,
        title: String = "",
        clientId: String = "",
    ): AppResult<String> {
        val body = buildJsonObject {
            put("content", content)
            if (title.isNotBlank()) put("title", title)
            if (clientId.isNotBlank()) put("client_id", clientId)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/daily", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success("已记入今日日报")
        }
    }

    suspend fun fetchDevlogs(
        pc: PairedPc,
        query: String = "",
        page: Int = 1,
        pageSize: Int = 15,
    ): AppResult<PageResult<DevlogEntry>> {
        val qs = buildString {
            append("page=$page&page_size=$pageSize")
            if (query.isNotBlank()) append("&q=${URLEncoder.encode(query.trim(), "UTF-8")}")
        }
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/devlog?$qs", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val list = r.data["entries"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    DevlogEntry(
                        id = o.long("id"),
                        day = o.str("day"),
                        title = o.str("title"),
                        content = o.str("content").ifBlank { o.str("excerpt") },
                        source = o.str("source"),
                        wordCount = o.int("word_count"),
                    )
                } ?: emptyList()
                val hasMore = r.data.optBool("has_more") ?: (list.size >= pageSize)
                AppResult.Success(PageResult(items = list, hasMore = hasMore))
            }
        }
    }

    suspend fun fetchDevlogDetail(pc: PairedPc, day: String): AppResult<DevlogEntry> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/devlog/${URLEncoder.encode(day.trim(), "UTF-8")}", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val o = r.data["entry"]?.jsonObject
                    ?: return AppResult.Failure("PARSE_ERROR", "开发日志详情缺失")
                AppResult.Success(
                    DevlogEntry(
                        id = o.long("id"),
                        day = o.str("day"),
                        title = o.str("title"),
                        content = o.str("content").ifBlank { o.str("excerpt") },
                        source = o.str("source"),
                        wordCount = o.int("word_count"),
                    )
                )
            }
        }
    }

    suspend fun executeRemote(
        pc: PairedPc,
        action: RemoteAction,
        minutes: Int? = null,
    ): AppResult<String> {
        val body = buildJsonObject {
            put("action", action.apiValue)
            if (minutes != null) put("minutes", minutes)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/remote", body)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 400 && r.code == "INVALID_ACTION") {
                    AppResult.Failure(r.code, "电脑端尚未重启加载新遥控动作，重启 desktop.py 后可用", r.httpStatus)
                } else {
                    r
                }
            }
            is AppResult.Success -> AppResult.Success(r.data.str("message").ifBlank { action.label })
        }
    }

    suspend fun fetchSysInfo(pc: PairedPc): AppResult<PcSysInfo> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/remote/sysinfo", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val d = r.data
                AppResult.Success(
                    PcSysInfo(
                        cpuPercent = d.optInt("cpu_percent"),
                        memPercent = d.optInt("mem_percent"),
                        memUsedGb = d.optDouble("mem_used_gb"),
                        memTotalGb = d.optDouble("mem_total_gb"),
                        diskFreeGb = d.optDouble("disk_free_gb"),
                        diskTotalGb = d.optDouble("disk_total_gb"),
                        uptimeSec = d.optLong("uptime_sec"),
                        activeWindow = d.str("active_window"),
                        wolMac = WolSender.normalizeMac(d.str("wol_mac")),
                    )
                )
            }
        }
    }

    suspend fun fetchScreenPreview(pc: PairedPc, maxWidth: Int = 960): AppResult<ScreenPreview> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/remote/screen?max_width=$maxWidth", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用远看画面功能", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val d = r.data
                val b64 = d.str("image_b64")
                if (b64.isBlank()) {
                    AppResult.Failure("EMPTY_SCREEN", "未获取到桌面预览画面")
                } else {
                    AppResult.Success(
                        ScreenPreview(
                            imageB64 = b64,
                            width = d.int("width"),
                            height = d.int("height"),
                            bytes = d.int("bytes"),
                            ts = d.long("ts"),
                        )
                    )
                }
            }
        }
    }

    /** 供 WorkManager 离线补传直接投递已序列化的 JSON 请求体。 */
    suspend fun replayRawPost(pc: PairedPc, rawPath: String, jsonBody: String): AppResult<JsonObject> {
        return signedJsonCall(pc, "POST", rawPath, jsonBody)
    }

    // ---------- V2：笔记、随身 AI 知识库与状态看板 ----------

    suspend fun fetchNotes(
        pc: PairedPc,
        query: String = "",
        folder: String = "",
        page: Int = 1,
        pageSize: Int = 20,
    ): AppResult<NotesPageResult> {
        val qs = buildString {
            append("page=$page&page_size=$pageSize")
            if (query.isNotBlank()) append("&q=${URLEncoder.encode(query.trim(), "UTF-8")}")
            if (folder.isNotBlank()) append("&folder=${URLEncoder.encode(folder.trim(), "UTF-8")}")
        }
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/notes?$qs", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用笔记功能", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val items = r.data["items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    val tags = o["tags"]?.jsonArray?.mapNotNull { t ->
                        runCatching { t.jsonPrimitive.content.trim() }.getOrNull()?.takeIf { it.isNotEmpty() }
                    }.orEmpty()
                    NoteSummary(
                        uid = o.str("uid"),
                        title = o.str("title").ifBlank { "无标题笔记" },
                        folder = o.str("folder"),
                        tags = tags,
                        pinned = o.optBool("pinned") ?: false,
                        wordCount = o.int("word_count"),
                        excerpt = o.str("excerpt"),
                        updatedAt = o.long("updated_at"),
                    )
                }.orEmpty()
                val folders = r.data["folders"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    NoteFolder(name = o.str("name"), count = o.int("count"))
                }.orEmpty()
                val total = r.data.int("total", items.size)
                val hasMore = r.data.optBool("has_more") ?: (items.size >= pageSize)
                AppResult.Success(
                    NotesPageResult(items = items, total = total, hasMore = hasMore, folders = folders)
                )
            }
        }
    }

    suspend fun fetchNoteDetail(pc: PairedPc, uid: String): AppResult<NoteDetail> {
        val safeUid = URLEncoder.encode(uid.trim(), "UTF-8")
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/notes/$safeUid", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val o = r.data["note"]?.jsonObject
                    ?: return AppResult.Failure("PARSE_ERROR", "笔记详情数据缺失")
                val tags = o["tags"]?.jsonArray?.mapNotNull { t ->
                    runCatching { t.jsonPrimitive.content.trim() }.getOrNull()?.takeIf { it.isNotEmpty() }
                }.orEmpty()
                AppResult.Success(
                    NoteDetail(
                        uid = o.str("uid"),
                        title = o.str("title").ifBlank { "无标题笔记" },
                        body = o.str("body"),
                        folder = o.str("folder"),
                        tags = tags,
                        pinned = o.optBool("pinned") ?: false,
                        wordCount = o.int("word_count"),
                        createdAt = o.long("created_at"),
                        updatedAt = o.long("updated_at"),
                    )
                )
            }
        }
    }

    suspend fun fetchCountdowns(pc: PairedPc, limit: Int = 20): AppResult<List<CountdownItem>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/countdowns?limit=$limit", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(parseCountdowns(r.data["items"]))
        }
    }

    /** 单次聚合首页接口（替代原先 6 次独立请求，延迟大幅降低）。 */
    suspend fun fetchHome(pc: PairedPc): AppResult<Pair<ConnectionSnapshot, HomeSnapshot>> {
        val t0 = System.nanoTime()
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/home", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val latency = ((System.nanoTime() - t0) / 1_000_000L).toInt().coerceAtLeast(1)
                val d = r.data
                val stObj = d["status"]?.jsonObject ?: d
                val stats = stObj["stats"]?.jsonObject
                val ep = activeEndpoints[pc.pcId] ?: pc.lanBaseUrl
                val status = ConnectionSnapshot(
                    online = true,
                    latencyMs = latency,
                    activeEndpoint = ep,
                    usingRemote = ep != pc.lanBaseUrl,
                    pcName = stObj.str("pc_name").ifBlank { pc.pcName },
                    version = stObj.str("version"),
                    wolMac = WolSender.normalizeMac(stObj.str("wol_mac")),
                    permissions = parsePermissions(stObj["permissions"]?.jsonObject),
                    todoToday = stats?.int("todo_today") ?: 0,
                    todoOverdue = stats?.int("todo_overdue") ?: 0,
                    inboxPending = stats?.int("inbox_pending") ?: 0,
                    sharedCount = stats?.int("shared_count") ?: 0,
                )
                val todos = d["today_todos"]?.jsonArray?.map { parseTodo(it.jsonObject) }.orEmpty()
                val inbox = d["inbox_items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    InboxItem(
                        id = o.str("id"),
                        title = o.str("title"),
                        body = o.str("preview").ifBlank { o.str("body") },
                        source = o.str("source"),
                        state = o.str("state"),
                        createdAt = o.long("created_at"),
                    )
                }.orEmpty()
                val notes = d["recent_notes"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    val tags = o["tags"]?.jsonArray?.mapNotNull { t ->
                        runCatching { t.jsonPrimitive.content.trim() }.getOrNull()?.takeIf { it.isNotEmpty() }
                    }.orEmpty()
                    NoteSummary(
                        uid = o.str("uid"),
                        title = o.str("title").ifBlank { "无标题笔记" },
                        folder = o.str("folder"),
                        tags = tags,
                        pinned = o.optBool("pinned") ?: false,
                        wordCount = o.int("word_count"),
                        excerpt = o.str("excerpt"),
                        updatedAt = o.long("updated_at"),
                    )
                }.orEmpty()
                val dash = d["dashboard"]?.jsonObject?.let { parseDashboard(it) }
                val countdowns = parseCountdowns(d["countdowns"])
                val weekSeries = d["week_series"]?.jsonArray?.mapNotNull { el ->
                    runCatching {
                        val o = el.jsonObject
                        com.daymark.companion.domain.model.WeekDayActivity(
                            day = o.str("day"),
                            manual = o.int("manual"),
                            git = o.int("git"),
                            todosDone = o.int("todos_done"),
                        )
                    }.getOrNull()
                }.orEmpty()
                val snap = HomeSnapshot(
                    todayTodos = todos,
                    overdueCount = status.todoOverdue,
                    inboxItems = inbox,
                    inboxTotal = d.int("inbox_total", status.inboxPending.coerceAtLeast(inbox.size)),
                    recentNotes = notes,
                    dashboard = dash,
                    dailyCount = d.int("daily_count"),
                    countdowns = countdowns,
                    weekSeries = weekSeries,
                )
                AppResult.Success(status to snap)
            }
        }
    }

    /** 拉取笔记正文内嵌图片（自动映射 /api/notes/file/<sha> 到鉴权只读接口，带 24MB 内存 LRU 与降采样）。 */
    suspend fun fetchNoteImage(pc: PairedPc, rawUrl: String): Bitmap? = withContext(Dispatchers.IO) {
        val clean = rawUrl.trim()
        if (clean.isBlank()) return@withContext null
        val cacheKey = "${pc.pcId}|$clean"
        noteImageCache.get(cacheKey)?.let { return@withContext it }

        val shaMatch = Regex("""(?:/api/notes/file/|/mobile/v1/notes/file/)([a-fA-F0-9]{64})""").find(clean)
        val req = if (shaMatch != null) {
            val sha = shaMatch.groupValues[1].lowercase()
            val baseUrl = resolveEndpoint(pc) ?: return@withContext null
            val rawPath = "/mobile/v1/notes/file/$sha"
            val unsigned = Request.Builder().url("$baseUrl$rawPath").get().build()
            val wirePath = unsigned.url.encodedPath
            val signed = unsigned.newBuilder()
            attachSignature(signed, pc, "GET", wirePath, ByteArray(0))
            signed.build()
        } else if (clean.startsWith("https://") || clean.startsWith("http://")) {
            Request.Builder().url(clean).get().build()
        } else {
            return@withContext null
        }

        val bytes = try {
            apiClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@withContext null
                val len = resp.body?.contentLength() ?: -1L
                if (len > 16L * 1024L * 1024L) return@withContext null
                resp.body?.bytes()
            }
        } catch (_: Exception) {
            null
        } ?: return@withContext null

        val bmp = decodeSampledBitmap(bytes, maxDim = 1440) ?: return@withContext null
        noteImageCache.put(cacheKey, bmp)
        bmp
    }

    private fun decodeSampledBitmap(bytes: ByteArray, maxDim: Int): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return null
        var sample = 1
        while (bounds.outWidth / sample > maxDim || bounds.outHeight / sample > maxDim) {
            sample *= 2
        }
        val opts = BitmapFactory.Options().apply { inSampleSize = sample }
        return runCatching { BitmapFactory.decodeByteArray(bytes, 0, bytes.size, opts) }.getOrNull()
    }

    private fun parseCountdowns(el: kotlinx.serialization.json.JsonElement?): List<CountdownItem> {
        return el?.jsonArray?.map { item ->
            val o = item.jsonObject
            CountdownItem(
                uid = o.str("uid"),
                title = o.str("title").ifBlank { "倒数日" },
                day = o.str("day"),
                kind = o.str("kind").ifBlank { "countdown" },
                repeat = o.str("repeat").ifBlank { "none" },
                lunar = o.optBool("lunar") ?: false,
                lunarLabel = o.str("lunar_label"),
                nextDay = o.str("next_day"),
                daysUntil = o.optInt("days_until"),
                daysSince = o.optInt("days_since"),
                daysLeft = o.optInt("days_left"),
                note = o.str("note"),
            )
        }.orEmpty()
    }

    private fun parseDashboard(d: JsonObject): DashboardSnapshot {
        val sysObj = d["system"]?.jsonObject
        val sys = PcSysInfo(
            cpuPercent = sysObj?.optInt("cpu_percent"),
            memPercent = sysObj?.optInt("mem_percent"),
            memUsedGb = sysObj?.optDouble("mem_used_gb"),
            memTotalGb = sysObj?.optDouble("mem_total_gb"),
            diskFreeGb = sysObj?.optDouble("disk_free_gb"),
            diskTotalGb = sysObj?.optDouble("disk_total_gb"),
            uptimeSec = sysObj?.optLong("uptime_sec"),
            activeWindow = sysObj?.str("active_window").orEmpty(),
            wolMac = WolSender.normalizeMac(sysObj?.str("wol_mac").orEmpty()),
        )
        val monObj = d["monitors"]?.jsonObject
        val monItems = monObj?.get("items")?.jsonArray?.map { el ->
            val o = el.jsonObject
            MonitorStatusItem(
                id = o.long("id"),
                name = o.str("name"),
                type = o.str("type"),
                target = o.str("target"),
                state = o.str("state"),
                active = o.optBool("active") ?: true,
                latencyMs = o.optDouble("latency_ms"),
                msg = o.str("msg"),
                uptime24h = o.optDouble("uptime_24h"),
                certDays = o.optInt("cert_days"),
                hasIncident = o.optBool("has_incident") ?: false,
            )
        }.orEmpty()
        val monitors = MonitorsSummary(
            total = monObj?.int("total") ?: monItems.size,
            up = monObj?.int("up") ?: 0,
            down = monObj?.int("down") ?: 0,
            degraded = monObj?.int("degraded") ?: 0,
            paused = monObj?.int("paused") ?: 0,
            expiringSoon = monObj?.int("expiring_soon") ?: 0,
            items = monItems,
        )
        val mtObj = d["media_tasks"]?.jsonObject
        val mtItems = mtObj?.get("items")?.jsonArray?.map { el ->
            val o = el.jsonObject
            MediaTaskStatusItem(
                id = o.str("id"),
                kind = o.str("kind"),
                tool = o.str("tool"),
                status = o.str("status"),
                percent = o.int("percent"),
                error = o.str("error"),
                createdAt = o.long("created_at"),
                finishedAt = o.long("finished_at"),
            )
        }.orEmpty()
        val mediaTasks = MediaTasksSummary(
            activeCount = mtObj?.int("active_count") ?: 0,
            total = mtObj?.int("total") ?: mtItems.size,
            items = mtItems,
        )
        val alerts = d["alerts"]?.jsonArray?.map { el ->
            val o = el.jsonObject
            DashboardAlert(
                key = o.str("key"),
                level = o.str("level"),
                kind = o.str("kind"),
                title = o.str("title"),
                detail = o.str("detail"),
            )
        }.orEmpty()
        return DashboardSnapshot(
            ts = d.long("ts"),
            system = sys,
            monitors = monitors,
            mediaTasks = mediaTasks,
            alerts = alerts,
            alertDigest = d.str("alert_digest"),
        )
    }

    suspend fun fetchDashboard(pc: PairedPc): AppResult<DashboardSnapshot> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/dashboard", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用状态看板", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> AppResult.Success(parseDashboard(r.data))
        }
    }

    suspend fun askAi(
        pc: PairedPc,
        question: String,
        history: List<Pair<String, String>>,
        useHistory: Boolean = true,
        enableTools: Boolean = true,
    ): AppResult<AiAskResponse> {
        val body = buildJsonObject {
            put("question", question)
            put("use_history", useHistory)
            put("enable_tools", enableTools)
            if (history.isNotEmpty()) {
                putJsonArray("history") {
                    history.takeLast(10).forEach { (role, content) ->
                        addJsonObject {
                            put("role", role)
                            put("content", content)
                        }
                    }
                }
            }
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/ai/ask", body)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用 AI 知识库", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val d = r.data
                AppResult.Success(
                    AiAskResponse(
                        jobId = d.str("job_id"),
                        model = d.str("model"),
                        noAiKey = d.optBool("no_ai_key") ?: false,
                        message = d.str("message"),
                        citations = parseCitations(d),
                        totalMatched = d.int("total_matched"),
                    )
                )
            }
        }
    }

    suspend fun pollAiResult(pc: PairedPc, jobId: String): AppResult<AiPollResult> {
        val safeId = URLEncoder.encode(jobId.trim(), "UTF-8")
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/ai/result?job_id=$safeId", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(parseAiPollResult(jobId, r.data))
        }
    }

    /** 实时数据变更 SSE 长连接（剪贴板 / 待办 / 收件箱 / 共享文件 / 笔记 / 日报 / 看板）。 */
    suspend fun streamEvents(
        pc: PairedPc,
        onConnected: () -> Unit = {},
        onEvent: suspend (SseEvent) -> Unit,
    ): SseStreamEnd = openSignedSse(
        pc = pc,
        rawPath = "/mobile/v1/events",
        onConnected = onConnected,
        onEvent = onEvent,
    )

    /** AI Copilot 逐 token 流式 SSE 连接（毫秒级增量推送，旧版电脑 404 时由仓储层无缝回退轮询）。 */
    suspend fun streamAiJob(
        pc: PairedPc,
        jobId: String,
        onConnected: () -> Unit = {},
        onEvent: suspend (SseEvent) -> Unit,
    ): SseStreamEnd {
        val safeId = URLEncoder.encode(jobId.trim(), "UTF-8")
        return openSignedSse(
            pc = pc,
            rawPath = "/mobile/v1/ai/stream?job_id=$safeId",
            onConnected = onConnected,
            onEvent = onEvent,
        )
    }

    private suspend fun openSignedSse(
        pc: PairedPc,
        rawPath: String,
        onConnected: () -> Unit,
        onEvent: suspend (SseEvent) -> Unit,
    ): SseStreamEnd {
        val baseUrl = resolveEndpoint(pc)
            ?: return SseStreamEnd.NetworkError("电脑当前不可达")
        val unsigned = Request.Builder()
            .url("$baseUrl$rawPath")
            .header("Accept", "text/event-stream")
            .header("Cache-Control", "no-cache")
            .get()
            .build()
        val wirePath = unsigned.url.encodedPath + (unsigned.url.encodedQuery?.let { "?$it" } ?: "")
        val signedBuilder = unsigned.newBuilder()
        attachSignature(signedBuilder, pc, "GET", wirePath, ByteArray(0))
        val call = sseClient.newCall(signedBuilder.build())
        return consumeSseCall(call, onConnected = onConnected, onEvent = onEvent)
    }

    internal fun parseAiPollResult(jobId: String, d: JsonObject): AiPollResult {
        val events = d["events"]?.jsonArray?.map { el ->
            val o = el.jsonObject
            AiToolEvent(
                label = o.str("label"),
                status = o.str("status"),
                summary = o.str("summary"),
            )
        }.orEmpty()
        return AiPollResult(
            jobId = d.str("job_id").ifBlank { jobId },
            text = d.str("text"),
            reasoning = d.str("reasoning"),
            done = d.optBool("done") ?: false,
            error = d.str("error"),
            stop = d.optBool("stop") ?: false,
            activity = d.str("activity"),
            events = events,
            citations = parseCitations(d),
            proposals = parseProposals(d["proposals"]),
            model = d.str("model"),
        )
    }

    internal fun parseAiStateUpdate(d: JsonObject): AiPollResult {
        val events = d["events"]?.jsonArray?.map { el ->
            val o = el.jsonObject
            AiToolEvent(
                label = o.str("label"),
                status = o.str("status"),
                summary = o.str("summary"),
            )
        }.orEmpty()
        return AiPollResult(
            jobId = d.str("job_id"),
            activity = d.str("activity"),
            events = events,
            citations = parseCitations(d),
            proposals = parseProposals(d["proposals"]),
            model = d.str("model"),
        )
    }

    suspend fun stopAi(pc: PairedPc, jobId: String): AppResult<Boolean> {
        val body = buildJsonObject { put("job_id", jobId) }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/ai/stop", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(true)
        }
    }

    suspend fun executeAiActions(pc: PairedPc, proposals: List<AiProposal>): AppResult<AiExecOutcome> {
        val body = buildJsonObject {
            putJsonArray("actions") {
                proposals.forEach { p ->
                    val el = runCatching { json.parseToJsonElement(p.rawJson) }.getOrNull()
                    if (el != null) {
                        add(el)
                    } else {
                        addJsonObject {
                            put("id", p.id)
                            put("kind", p.kind)
                            put("title", p.title)
                        }
                    }
                }
            }
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/ai/execute", body)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后再执行 AI 确认操作", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> AppResult.Success(parseExecOutcome(r.data))
        }
    }

    suspend fun fetchAiSessions(pc: PairedPc, limit: Int = 40): AppResult<List<AiChatSession>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/ai/sessions?limit=$limit", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) AppResult.Success(emptyList()) else r
            }
            is AppResult.Success -> {
                val list = r.data["sessions"]?.jsonArray?.mapNotNull { el ->
                    runCatching { parseChatSession(el.jsonObject) }.getOrNull()
                }.orEmpty()
                AppResult.Success(list)
            }
        }
    }

    suspend fun saveAiSession(pc: PairedPc, session: AiChatSession): AppResult<Boolean> {
        // 转换回电脑端 global_chat_sessions 的 turns 格式，实现手机与电脑无缝互通
        val turns = buildList {
            val msgs = session.messages
            var i = 0
            while (i < msgs.size) {
                val cur = msgs[i]
                if (cur.role == "user") {
                    val next = msgs.getOrNull(i + 1)?.takeIf { it.role == "assistant" }
                    add(cur to next)
                    i += if (next != null) 2 else 1
                } else {
                    add(null to cur)
                    i++
                }
            }
        }
        val body = buildJsonObject {
            put("session", buildJsonObject {
                put("id", session.id)
                put("title", session.title.ifBlank { "新对话" })
                put("pinned", session.pinned)
                put("createdAt", session.createdAt)
                put("updatedAt", session.updatedAt)
                putJsonArray("turns") {
                    turns.forEachIndexed { idx, (u, a) ->
                        addJsonObject {
                            put("id", a?.id ?: u?.id ?: "${session.id}-$idx")
                            put("question", u?.content.orEmpty())
                            put("answer", a?.content.orEmpty())
                            put("reasoning", a?.reasoning.orEmpty())
                            put("at", a?.createdAt ?: u?.createdAt ?: session.updatedAt)
                            put("useHistory", true)
                            put("model", a?.model.orEmpty())
                            put("error", a?.error.orEmpty())
                            if (!a?.events.isNullOrEmpty()) {
                                putJsonArray("events") {
                                    a!!.events.forEach { ev ->
                                        addJsonObject {
                                            put("label", ev.label)
                                            put("status", ev.status)
                                            put("summary", ev.summary)
                                        }
                                    }
                                }
                            }
                            if (!a?.citations.isNullOrEmpty()) {
                                putJsonArray("citations") {
                                    a!!.citations.forEach { c ->
                                        addJsonObject {
                                            put("ref", c.ref)
                                            put("source_label", c.source)
                                            put("title", c.title)
                                            put("snippet", c.snippet)
                                            put("day", c.day)
                                        }
                                    }
                                }
                            }
                            if (!a?.proposals.isNullOrEmpty()) {
                                putJsonArray("proposals") {
                                    a!!.proposals.forEach { p ->
                                        val el = runCatching { json.parseToJsonElement(p.rawJson) }.getOrNull()
                                        if (el != null) add(el)
                                    }
                                }
                            }
                            a?.execOutcome?.let { out ->
                                put("proposalState", buildJsonObject {
                                    put("status", "done")
                                    put("executed", out.executed)
                                    put("total", out.total)
                                    putJsonArray("results") {
                                        out.results.forEach { item ->
                                            addJsonObject {
                                                put("id", item.id)
                                                put("ok", item.ok)
                                                put("kind", item.kind)
                                                put("title", item.title)
                                                put("detail", item.detail)
                                                put("error", item.error)
                                            }
                                        }
                                    }
                                })
                            }
                        }
                    }
                }
            })
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/ai/sessions", body)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(true)
        }
    }

    suspend fun deleteAiSession(pc: PairedPc, sessionId: String): AppResult<Boolean> {
        val safeId = URLEncoder.encode(sessionId.trim(), "UTF-8")
        return when (val r = signedJsonCall(pc, "DELETE", "/mobile/v1/ai/sessions/$safeId", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(true)
        }
    }

    // ---------- M14：语音速记与智能分流 ----------

    suspend fun voiceTriage(
        pc: PairedPc,
        text: String,
        mode: String = "auto",
        preview: Boolean = false,
        useAi: Boolean = true,
        target: String = "",
        title: String = "",
        content: String = "",
        tags: String = "",
        priority: Int? = null,
        clientId: String = "",
    ): AppResult<VoiceTriageResult> {
        val body = buildJsonObject {
            put("text", text)
            put("mode", mode)
            put("preview", preview)
            put("use_ai", useAi)
            if (target.isNotBlank()) put("target", target)
            if (title.isNotBlank()) put("title", title)
            if (content.isNotBlank()) put("content", content)
            if (tags.isNotBlank()) put("tags", tags)
            if (priority != null) put("priority", priority)
            if (clientId.isNotBlank()) put("client_id", clientId)
        }.toString()
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/voice/triage", body)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用语音智能分流", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val d = r.data
                AppResult.Success(
                    VoiceTriageResult(
                        target = d.str("target").ifBlank { "inbox" },
                        title = d.str("title").ifBlank { text.take(48) },
                        content = d.str("content").ifBlank { text },
                        tags = d.str("tags"),
                        priority = d.int("priority", 1),
                        reason = d.str("reason"),
                        engine = d.str("engine").ifBlank { "rules" },
                        message = d.str("message"),
                    )
                )
            }
        }
    }

    // ---------- M18：自动化任务遥控 ----------

    suspend fun fetchAutoTasks(pc: PairedPc): AppResult<List<AutoTaskItem>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/auto/tasks", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用自动化遥控", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val items = r.data["tasks"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    val runs = o["recent_runs"]?.jsonArray?.map { re ->
                        val ro = re.jsonObject
                        AutoRunSummary(
                            id = ro.long("id"),
                            status = ro.str("status"),
                            trigger = ro.str("trigger"),
                            startedAt = ro.long("started_at"),
                            finishedAt = ro.long("finished_at"),
                            summary = ro.str("summary"),
                            error = ro.str("error"),
                        )
                    }.orEmpty()
                    AutoTaskItem(
                        id = o.long("id"),
                        name = o.str("name"),
                        goal = o.str("goal"),
                        enabled = o.optBool("enabled") ?: true,
                        scheduleLabel = o.str("schedule_label"),
                        lastRun = o.long("last_run"),
                        lastStatus = o.str("last_status"),
                        running = o.optBool("running") ?: false,
                        recentRuns = runs,
                    )
                }.orEmpty()
                AppResult.Success(items)
            }
        }
    }

    suspend fun triggerAutoTask(pc: PairedPc, taskId: Long): AppResult<String> {
        return when (val r = signedJsonCall(pc, "POST", "/mobile/v1/auto/tasks/$taskId/run", "{}")) {
            is AppResult.Failure -> r
            is AppResult.Success -> AppResult.Success(r.data.str("message").ifBlank { "已触发任务开始运行" })
        }
    }

    // ---------- M19：授权目录只读浏览 ----------

    suspend fun fetchBrowseRoots(pc: PairedPc): AppResult<List<BrowseRoot>> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/browse/roots", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用目录浏览", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val roots = r.data["roots"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    BrowseRoot(
                        id = o.str("id"),
                        name = o.str("name"),
                        pathHint = o.str("path_hint"),
                    )
                }.orEmpty()
                AppResult.Success(roots)
            }
        }
    }

    suspend fun fetchBrowseList(
        pc: PairedPc,
        rootId: String,
        rel: String = "",
        query: String = "",
    ): AppResult<BrowseListing> {
        val qs = buildString {
            append("root=${URLEncoder.encode(rootId.trim(), "UTF-8")}")
            if (rel.isNotBlank()) append("&rel=${URLEncoder.encode(rel.trim(), "UTF-8")}")
            if (query.isNotBlank()) append("&q=${URLEncoder.encode(query.trim(), "UTF-8")}")
        }
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/browse/list?$qs", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val d = r.data
                val rootObj = d["root"]?.jsonObject
                val root = BrowseRoot(
                    id = rootObj?.str("id").orEmpty().ifBlank { rootId },
                    name = rootObj?.str("name").orEmpty().ifBlank { "目录" },
                )
                val parentRaw = d["parent_rel"]?.let { el ->
                    runCatching {
                        val s = el.jsonPrimitive.content
                        if (s == "null") null else s
                    }.getOrNull()
                }
                val items = d["items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    BrowseEntry(
                        name = o.str("name"),
                        rel = o.str("rel"),
                        isDir = o.optBool("is_dir") ?: false,
                        size = o.long("size"),
                        mtimeMs = o.long("mtime_ms"),
                        ext = o.str("ext"),
                    )
                }.orEmpty()
                AppResult.Success(
                    BrowseListing(
                        root = root,
                        rel = d.str("rel"),
                        parentRel = parentRaw,
                        total = d.int("total", items.size),
                        truncated = d.optBool("truncated") ?: false,
                        items = items,
                    )
                )
            }
        }
    }

    fun getCachedBrowseImage(pcId: String, rootId: String, rel: String, maxSide: Int): Bitmap? {
        return browseImageCache.get("$pcId|$rootId|$rel|$maxSide")
    }

    /** 拉取授权目录图片的高速缩放缩略图（360px）或清晰预览图（1600px），带 32MB LRU 缓存。 */
    suspend fun fetchBrowseImage(
        pc: PairedPc,
        rootId: String,
        rel: String,
        maxSide: Int = 360,
    ): Bitmap? = withContext(Dispatchers.IO) {
        val side = maxSide.coerceIn(120, 1920)
        val cacheKey = "${pc.pcId}|$rootId|$rel|$side"
        browseImageCache.get(cacheKey)?.let { return@withContext it }

        val baseUrl = resolveEndpoint(pc) ?: return@withContext null
        val qs = "root=${URLEncoder.encode(rootId.trim(), "UTF-8")}" +
            "&rel=${URLEncoder.encode(rel.trim(), "UTF-8")}" +
            "&size=$side"
        val rawPath = "/mobile/v1/browse/thumb?$qs"
        val unsigned = Request.Builder().url("$baseUrl$rawPath").get().build()
        val wirePath = unsigned.url.encodedPath + (unsigned.url.encodedQuery?.let { "?$it" } ?: "")
        val signed = unsigned.newBuilder()
        attachSignature(signed, pc, "GET", wirePath, ByteArray(0))
        val bytes = runCatching {
            apiClient.newCall(signed.build()).execute().use { resp ->
                if (resp.isSuccessful) {
                    resp.body?.bytes()
                } else if (resp.code == 404 && side >= 1000) {
                    // 旧版电脑尚未重启时，全屏点击预览可降级读取原图并本机降采样
                    val dlQs = "root=${URLEncoder.encode(rootId.trim(), "UTF-8")}&rel=${URLEncoder.encode(rel.trim(), "UTF-8")}"
                    val dlUnsigned = Request.Builder().url("$baseUrl/mobile/v1/browse/download?$dlQs").get().build()
                    val dlWire = dlUnsigned.url.encodedPath + (dlUnsigned.url.encodedQuery?.let { "?$it" } ?: "")
                    val dlSigned = dlUnsigned.newBuilder()
                    attachSignature(dlSigned, pc, "GET", dlWire, ByteArray(0))
                    apiClient.newCall(dlSigned.build()).execute().use { r2 ->
                        if (r2.isSuccessful) r2.body?.bytes() else null
                    }
                } else {
                    null
                }
            }
        }.getOrNull() ?: return@withContext null

        val bmp = decodeSampledBitmap(bytes, maxDim = side) ?: return@withContext null
        browseImageCache.put(cacheKey, bmp)
        bmp
    }

    /** 读取授权目录内文本/代码/Markdown 文件的只读预览内容（前 128 KB）。 */
    suspend fun fetchBrowseTextPreview(
        pc: PairedPc,
        rootId: String,
        rel: String,
    ): AppResult<BrowseTextPreview> {
        val qs = "root=${URLEncoder.encode(rootId.trim(), "UTF-8")}" +
            "&rel=${URLEncoder.encode(rel.trim(), "UTF-8")}"
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/browse/preview?$qs", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404 && r.code == "NOT_FOUND") {
                    AppResult.Failure("NOT_SUPPORTED", "请先重启电脑端 desktop.py 以启用文本在线预览", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val d = r.data
                AppResult.Success(
                    BrowseTextPreview(
                        name = d.str("name"),
                        rel = d.str("rel"),
                        ext = d.str("ext"),
                        size = d.long("size"),
                        truncated = d.optBool("truncated") ?: false,
                        lines = d.int("lines"),
                        text = d.str("text"),
                    ),
                )
            }
        }
    }

    // ---------- M20：指纹查 2FA 动态码 ----------

    suspend fun fetchTotpItems(pc: PairedPc): AppResult<TotpListResult> {
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/totp/items", null)) {
            is AppResult.Failure -> {
                if (r.httpStatus == 404) {
                    AppResult.Failure("NOT_SUPPORTED", "请重启电脑端 desktop.py 后使用 2FA 动态码", 404)
                } else {
                    r
                }
            }
            is AppResult.Success -> {
                val d = r.data
                val items = d["items"]?.jsonArray?.map { el ->
                    val o = el.jsonObject
                    val tags = o["tags"]?.jsonArray?.mapNotNull { t ->
                        runCatching { t.jsonPrimitive.content.trim() }.getOrNull()?.takeIf { it.isNotEmpty() }
                    }.orEmpty()
                    TotpAccountItem(
                        id = o.str("id"),
                        title = o.str("title"),
                        usernameMasked = o.str("username_masked"),
                        favorite = o.optBool("favorite") ?: false,
                        tags = tags,
                    )
                }.orEmpty()
                AppResult.Success(
                    TotpListResult(
                        hasVault = d.optBool("has_vault") ?: false,
                        locked = d.optBool("locked") ?: true,
                        items = items,
                    )
                )
            }
        }
    }

    suspend fun fetchTotpCode(pc: PairedPc, entryId: String): AppResult<TotpCodeResult> {
        val safeId = URLEncoder.encode(entryId.trim(), "UTF-8")
        return when (val r = signedJsonCall(pc, "GET", "/mobile/v1/totp/items/$safeId/code", null)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val d = r.data
                AppResult.Success(
                    TotpCodeResult(
                        id = d.str("id").ifBlank { entryId },
                        code = d.str("code"),
                        period = d.int("period", 30).coerceAtLeast(1),
                        remaining = d.int("remaining", 0).coerceAtLeast(0),
                    )
                )
            }
        }
    }

    private fun parseChatSession(o: JsonObject): AiChatSession {
        val sid = o.str("id")
        val msgs = mutableListOf<AiChatMessage>()
        val turns = o["turns"]?.jsonArray.orEmpty()
        turns.forEachIndexed { idx, el ->
            val t = el.jsonObject
            val tid = t.str("id").ifBlank { "${sid}_$idx" }
            val at = t.long("at")
            val q = t.str("question")
            if (q.isNotBlank()) {
                msgs.add(
                    AiChatMessage(
                        id = "u_$tid",
                        role = "user",
                        content = q,
                        createdAt = at,
                    )
                )
            }
            val ans = t.str("answer")
            val err = t.str("error")
            val proposals = parseProposals(t["proposals"])
            val execOutcome = t["proposalState"]?.let { ps ->
                runCatching { parseExecOutcome(ps.jsonObject) }.getOrNull()
            }?.takeIf { it.results.isNotEmpty() || it.executed > 0 }
            if (ans.isNotBlank() || err.isNotBlank() || proposals.isNotEmpty()) {
                val events = t["events"]?.jsonArray?.map { evEl ->
                    val ev = evEl.jsonObject
                    AiToolEvent(
                        label = ev.str("label").ifBlank { ev.str("tool") },
                        status = ev.str("status"),
                        summary = ev.str("summary"),
                    )
                }.orEmpty()
                msgs.add(
                    AiChatMessage(
                        id = "a_$tid",
                        role = "assistant",
                        content = ans,
                        reasoning = t.str("reasoning"),
                        events = events,
                        citations = parseCitations(t),
                        proposals = proposals,
                        execOutcome = execOutcome,
                        model = t.str("model"),
                        error = err,
                        createdAt = at,
                    )
                )
            }
        }
        return AiChatSession(
            id = sid,
            title = o.str("title").ifBlank { "历史对话" },
            pinned = o.optBool("pinned") ?: false,
            createdAt = o.long("createdAt"),
            updatedAt = o.long("updatedAt"),
            messages = msgs,
        )
    }

    private fun parseProposals(rawEl: kotlinx.serialization.json.JsonElement?): List<AiProposal> {
        val arr = runCatching { rawEl?.jsonArray }.getOrNull() ?: return emptyList()
        return arr.mapNotNull { el ->
            val o = runCatching { el.jsonObject }.getOrNull() ?: return@mapNotNull null
            val kind = o.str("kind")
            if (kind.isBlank()) return@mapNotNull null
            val label = o.str("label").ifBlank {
                when (kind) {
                    "create_note" -> "新建笔记"
                    "create_todo" -> "新建待办"
                    "save_inbox" -> "存入收件箱"
                    "save_daily_entry" -> "记入日报"
                    "complete_todo" -> "完成待办"
                    "create_countdown" -> "新建倒数日"
                    "trigger_auto_task" -> "触发自动化"
                    else -> "待确认操作"
                }
            }
            val title = o.str("title").ifBlank {
                o.str("content").lineSequence().firstOrNull().orEmpty().take(50)
            }.ifBlank { label }
            val subtitle = when (kind) {
                "create_note" -> buildList {
                    val f = o.str("folder")
                    if (f.isNotBlank()) add("分组：$f")
                    val tags = o.str("tags")
                    if (tags.isNotBlank()) add("#$tags")
                }.joinToString(" · ")
                "create_todo" -> buildList {
                    val due = o.str("due_date")
                    if (due.isNotBlank()) add("截止 $due")
                    val p = o.optInt("priority")
                    if (p == 2) add("高优先级")
                    val tags = o.str("tags")
                    if (tags.isNotBlank()) add("#$tags")
                }.joinToString(" · ")
                "save_daily_entry" -> o.str("day").takeIf { it.isNotBlank() }?.let { "日期：$it" }.orEmpty()
                "create_countdown" -> o.str("day").takeIf { it.isNotBlank() }?.let { "目标日：$it" }.orEmpty()
                else -> ""
            }
            val preview = when (kind) {
                "create_note" -> o.str("body")
                "save_inbox" -> o.str("text")
                "save_daily_entry" -> o.str("content")
                "create_todo" -> o.str("notes")
                else -> o.str("note")
            }.trim().take(240)
            AiProposal(
                id = o.str("id").ifBlank { "${kind}_${title.hashCode()}" },
                kind = kind,
                label = label,
                title = title,
                subtitle = subtitle,
                preview = preview,
                rawJson = o.toString(),
            )
        }
    }

    private fun parseExecOutcome(o: JsonObject): AiExecOutcome {
        val items = o["results"]?.jsonArray?.mapNotNull { el ->
            val r = runCatching { el.jsonObject }.getOrNull() ?: return@mapNotNull null
            AiExecItemResult(
                id = r.str("id"),
                ok = r.optBool("ok") ?: false,
                kind = r.str("kind"),
                title = r.str("title"),
                detail = r.str("detail"),
                error = r.str("error"),
            )
        }.orEmpty()
        return AiExecOutcome(
            executed = o.int("executed", items.count { it.ok }),
            total = o.int("total", items.size),
            results = items,
        )
    }

    private fun parseCitations(d: JsonObject): List<AiCitation> {
        return d["citations"]?.jsonArray?.map { el ->
            val o = el.jsonObject
            AiCitation(
                ref = o.str("ref"),
                source = o.str("source_label").ifBlank { o.str("source") },
                title = o.str("title"),
                snippet = o.str("snippet").ifBlank { o.str("excerpt") },
                day = o.str("day").ifBlank { o.str("date") },
            )
        }.orEmpty()
    }

    // ---------- 底层签名请求与多端点切换 ----------

    private suspend fun signedJsonCall(
        pc: PairedPc,
        method: String,
        rawPath: String,
        jsonBody: String?,
    ): AppResult<JsonObject> = withContext(Dispatchers.IO) {
        val candidates = buildOrderedEndpoints(pc)
        if (candidates.isEmpty()) {
            return@withContext AppResult.Failure("NO_ENDPOINT", "未配置电脑地址", isNetworkError = true)
        }
        val bodyBytes = jsonBody?.toByteArray(Charsets.UTF_8) ?: ByteArray(0)
        var lastNetErr: AppResult.Failure? = null

        for (base in candidates) {
            val preBuilder = Request.Builder().url("$base$rawPath")
            when (method) {
                "POST" -> preBuilder.post(bodyBytes.toRequestBody(jsonMediaType))
                "DELETE" -> preBuilder.delete()
                else -> preBuilder.get()
            }
            val unsigned = preBuilder.build()
            val wirePath = unsigned.url.encodedPath + (unsigned.url.encodedQuery?.let { "?$it" } ?: "")
            val reqBuilder = unsigned.newBuilder()
            attachSignature(reqBuilder, pc, method, wirePath, bodyBytes)
            try {
                apiClient.newCall(reqBuilder.build()).execute().use { resp ->
                    val txt = resp.body?.string().orEmpty()
                    markEndpointWarm(pc.pcId, base)
                    if (!resp.isSuccessful) {
                        return@withContext parseError(resp.code, txt)
                    }
                    return@withContext AppResult.Success(json.parseToJsonElement(txt).jsonObject)
                }
            } catch (e: IOException) {
                lastNetErr = AppResult.Failure(
                    code = "NETWORK_ERROR",
                    message = "电脑当前离线或网络切换中（${e.message ?: "连接超时"}）",
                    isNetworkError = true,
                )
            } catch (e: Exception) {
                return@withContext AppResult.Failure("PARSE_ERROR", "响应解析失败：${e.message}")
            }
        }
        lastNetErr ?: AppResult.Failure("NETWORK_ERROR", "无法连接电脑", isNetworkError = true)
    }

    private fun buildOrderedEndpoints(pc: PairedPc): List<String> {
        val all = pc.candidateBaseUrls()
        val cached = activeEndpoints[pc.pcId]
        return if (cached != null && all.contains(cached)) {
            listOf(cached) + all.filterNot { it == cached }
        } else {
            all
        }
    }

    private suspend fun resolveEndpoint(pc: PairedPc): String? {
        val candidates = buildOrderedEndpoints(pc)
        val cached = activeEndpoints[pc.pcId]
        val warmedAt = activeEndpointAt[pc.pcId] ?: 0L
        // 60 秒内刚成功通信过的热端点直接复用，省掉一次冗余 /ping 往返
        if (cached != null && candidates.contains(cached) && (System.currentTimeMillis() - warmedAt) < 60_000L) {
            return cached
        }
        for (base in candidates) {
            if (ping(base) is AppResult.Success) {
                markEndpointWarm(pc.pcId, base)
                return base
            }
        }
        return candidates.firstOrNull()
    }

    private fun attachSignature(
        builder: Request.Builder,
        pc: PairedPc,
        method: String,
        rawPath: String,
        bodyBytes: ByteArray,
    ) {
        val ts = System.currentTimeMillis() / 1000L
        val nonce = Signer.generateNonce()
        val bodyHash = Signer.sha256Hex(bodyBytes)
        val sign = Signer.sign(pc.deviceSecret, method, rawPath, ts, nonce, bodyHash)
        builder
            .header("X-Daymark-Device", pc.deviceId)
            .header("X-Daymark-Ts", ts.toString())
            .header("X-Daymark-Nonce", nonce)
            .header("X-Daymark-Sign", sign)
            .header("X-Daymark-App-Ver", BuildConfig.VERSION_NAME)
    }

    private fun parseError(httpStatus: Int, bodyText: String): AppResult.Failure {
        val obj = runCatching { json.parseToJsonElement(bodyText).jsonObject }.getOrNull()
        val code = obj?.str("code").orEmpty().ifBlank { "HTTP_$httpStatus" }
        val msg = obj?.str("error").orEmpty().ifBlank { "请求失败（HTTP $httpStatus）" }
        return AppResult.Failure(code = code, message = msg, httpStatus = httpStatus, isNetworkError = false)
    }

    private fun parsePermissions(obj: JsonObject?): DevicePermissions {
        if (obj == null) return DevicePermissions()
        return DevicePermissions(
            files = obj["files"]?.jsonPrimitive?.booleanOrNull ?: true,
            clipboard = obj["clipboard"]?.jsonPrimitive?.booleanOrNull ?: true,
            ocr = obj["ocr"]?.jsonPrimitive?.booleanOrNull ?: true,
            records = obj["records"]?.jsonPrimitive?.booleanOrNull ?: true,
            ai = obj["ai"]?.jsonPrimitive?.booleanOrNull ?: true,
            remote = obj["remote"]?.jsonPrimitive?.booleanOrNull ?: false,
            auto = obj["auto"]?.jsonPrimitive?.booleanOrNull ?: false,
            browse = obj["browse"]?.jsonPrimitive?.booleanOrNull ?: false,
            totp = obj["totp"]?.jsonPrimitive?.booleanOrNull ?: false,
        )
    }

    private fun parseTodo(o: JsonObject): TodoItem {
        val tagsRaw = o.str("tags")
        return TodoItem(
            id = o.long("id"),
            title = o.str("title"),
            notes = o.str("notes"),
            done = (o.int("done") != 0) || (o["done"]?.jsonPrimitive?.booleanOrNull == true),
            priority = o.int("priority", 1),
            tags = tagsRaw.split(",").map { it.trim() }.filter { it.isNotEmpty() },
            dueAt = o["due_at"]?.jsonPrimitive?.longOrNull,
            pinned = (o.int("pinned") != 0) || (o["pinned"]?.jsonPrimitive?.booleanOrNull == true),
        )
    }

    private data class UriMeta(val name: String, val size: Long, val mime: String)

    private fun queryUriMeta(uri: Uri): UriMeta {
        var name = "file_${System.currentTimeMillis()}"
        var size = -1L
        val mime = context.contentResolver.getType(uri) ?: "application/octet-stream"
        context.contentResolver.query(uri, null, null, null, null)?.use { c ->
            if (c.moveToFirst()) {
                val nameIdx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (nameIdx >= 0) {
                    val v = c.getString(nameIdx)
                    if (!v.isNullOrBlank()) name = v
                }
                val sizeIdx = c.getColumnIndex(OpenableColumns.SIZE)
                if (sizeIdx >= 0 && !c.isNull(sizeIdx)) {
                    size = c.getLong(sizeIdx)
                }
            }
        }
        return UriMeta(name = name, size = size, mime = mime)
    }

    private data class DownloadDest(
        val outputStream: OutputStream,
        val displayUri: String,
        val onComplete: () -> Unit,
        val onAbort: () -> Unit,
    )

    private fun openDownloadDestination(fileName: String): DownloadDest {
        val safeName = fileName.replace(Regex("""[\\/:*?"<>|]"""), "_").ifBlank { "daymark_file" }
        val ext = safeName.substringAfterLast('.', "").lowercase()
        val mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext) ?: "application/octet-stream"

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val resolver = context.contentResolver
            val inserted = runCatching {
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, safeName)
                    put(MediaStore.Downloads.MIME_TYPE, mime)
                    put(MediaStore.Downloads.RELATIVE_PATH, "${Environment.DIRECTORY_DOWNLOADS}/Daymark")
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: throw IOException("MediaStore 未返回目标 URI")
                val os = resolver.openOutputStream(uri)
                    ?: run {
                        runCatching { resolver.delete(uri, null, null) }
                        throw IOException("无法打开系统下载写入流")
                    }
                DownloadDest(
                    outputStream = os,
                    displayUri = uri.toString(),
                    onComplete = {
                        val done = ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }
                        runCatching { resolver.update(uri, done, null, null) }
                    },
                    onAbort = {
                        runCatching { resolver.delete(uri, null, null) }
                    },
                )
            }.getOrNull()
            if (inserted != null) return inserted
        }

        // 兜底写入应用专属外部下载目录并通过 FileProvider 提供可打开 URI
        val dir = File(
            context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: context.filesDir,
            "Daymark",
        ).apply { mkdirs() }
        var file = File(dir, safeName)
        if (file.exists()) {
            val stem = safeName.substringBeforeLast('.', safeName)
            val dotExt = if (safeName.contains('.')) ".${safeName.substringAfterLast('.')}" else ""
            file = File(dir, "${stem}_${System.currentTimeMillis() % 100000}$dotExt")
        }
        val shareUri = runCatching {
            FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", file).toString()
        }.getOrDefault(file.absolutePath)
        return DownloadDest(
            outputStream = FileOutputStream(file),
            displayUri = shareUri,
            onComplete = {},
            onAbort = { runCatching { file.delete() } },
        )
    }
}

private fun JsonObject.str(key: String): String =
    runCatching { this[key]?.jsonPrimitive?.content ?: "" }.getOrDefault("")

private fun JsonObject.int(key: String, default: Int = 0): Int =
    runCatching { this[key]?.jsonPrimitive?.intOrNull ?: default }.getOrDefault(default)

private fun JsonObject.long(key: String, default: Long = 0L): Long =
    runCatching { this[key]?.jsonPrimitive?.longOrNull ?: default }.getOrDefault(default)

private fun JsonObject.optInt(key: String): Int? =
    runCatching { this[key]?.jsonPrimitive?.intOrNull }.getOrNull()

private fun JsonObject.optBool(key: String): Boolean? =
    runCatching { this[key]?.jsonPrimitive?.content?.toBooleanStrictOrNull() }.getOrNull()

private fun JsonObject.optLong(key: String): Long? =
    runCatching { this[key]?.jsonPrimitive?.longOrNull }.getOrNull()

private fun JsonObject.optDouble(key: String): Double? =
    runCatching { this[key]?.jsonPrimitive?.content?.toDoubleOrNull() }.getOrNull()
