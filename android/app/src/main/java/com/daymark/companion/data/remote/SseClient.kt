package com.daymark.companion.data.remote

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.isActive
import kotlinx.coroutines.job
import kotlinx.coroutines.withContext
import okhttp3.Call
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStreamReader

/** 标准 Server-Sent Events 帧结构。 */
data class SseEvent(
    val id: String = "",
    val event: String = "message",
    val data: String = "",
)

/** SSE 流结束原因，供仓储层区分正常结束、取消、404 降级和断线重连。 */
sealed class SseStreamEnd {
    data object Completed : SseStreamEnd()
    data object Cancelled : SseStreamEnd()
    data class HttpError(val code: Int, val message: String) : SseStreamEnd()
    data class NetworkError(val message: String) : SseStreamEnd()
}

/**
 * 纯 Kotlin WHATWG SSE 行解析器（零 Android 依赖，可直接在 JVM 单元测试验证）：
 * - 自动忽略 `: ping` 等心跳注释行；
 * - 支持多行 `data:` 拼接、自定义 `event:` 与 `id:` 字段、CRLF/LF 换行。
 */
class SseLineParser {
    private var eventType: String = ""
    private var eventId: String = ""
    private val dataLines = mutableListOf<String>()

    fun feedLine(rawLine: String): SseEvent? {
        val line = rawLine.trimEnd('\r')
        if (line.isEmpty()) {
            return dispatch()
        }
        if (line.startsWith(":")) {
            return null
        }
        val colon = line.indexOf(':')
        val field: String
        val value: String
        if (colon < 0) {
            field = line
            value = ""
        } else {
            field = line.substring(0, colon)
            val rest = line.substring(colon + 1)
            value = if (rest.startsWith(" ")) rest.substring(1) else rest
        }
        when (field) {
            "event" -> eventType = value.trim()
            "id" -> eventId = value.trim()
            "data" -> dataLines.add(value)
        }
        return null
    }

    fun flush(): SseEvent? = dispatch()

    private fun dispatch(): SseEvent? {
        if (eventType.isEmpty() && eventId.isEmpty() && dataLines.isEmpty()) {
            return null
        }
        val ev = SseEvent(
            id = eventId,
            event = eventType.ifBlank { "message" },
            data = dataLines.joinToString("\n"),
        )
        eventType = ""
        eventId = ""
        dataLines.clear()
        return ev
    }
}

/** 在 IO 调度器上流式消费一条 OkHttp SSE 响应，协程取消时立刻中止底层 Socket 读阻塞。 */
suspend fun consumeSseCall(
    call: Call,
    onConnected: () -> Unit = {},
    onEvent: suspend (SseEvent) -> Unit,
): SseStreamEnd = withContext(Dispatchers.IO) {
    val handle = currentCoroutineContext().job.invokeOnCompletion {
        call.cancel()
    }
    try {
        call.execute().use { resp ->
            if (!resp.isSuccessful) {
                val errBody = runCatching { resp.body?.string().orEmpty() }.getOrDefault("")
                return@withContext SseStreamEnd.HttpError(
                    code = resp.code,
                    message = errBody.ifBlank { "HTTP ${resp.code}" },
                )
            }
            val body = resp.body ?: return@withContext SseStreamEnd.Completed
            onConnected()
            val parser = SseLineParser()
            BufferedReader(InputStreamReader(body.byteStream(), Charsets.UTF_8)).use { reader ->
                while (currentCoroutineContext().isActive) {
                    val line = reader.readLine() ?: break
                    val ev = parser.feedLine(line)
                    if (ev != null) {
                        onEvent(ev)
                    }
                }
                if (currentCoroutineContext().isActive) {
                    parser.flush()?.let { onEvent(it) }
                }
            }
            if (!currentCoroutineContext().isActive || call.isCanceled()) {
                SseStreamEnd.Cancelled
            } else {
                SseStreamEnd.Completed
            }
        }
    } catch (e: CancellationException) {
        call.cancel()
        throw e
    } catch (e: IOException) {
        if (call.isCanceled() || !currentCoroutineContext().isActive) {
            SseStreamEnd.Cancelled
        } else {
            SseStreamEnd.NetworkError(e.message ?: "SSE 连接断开")
        }
    } catch (e: Exception) {
        if (call.isCanceled() || !currentCoroutineContext().isActive) {
            SseStreamEnd.Cancelled
        } else {
            SseStreamEnd.NetworkError(e.message ?: "SSE 流异常")
        }
    } finally {
        handle.dispose()
    }
}
