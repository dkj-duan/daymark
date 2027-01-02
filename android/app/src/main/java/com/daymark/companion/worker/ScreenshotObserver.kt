package com.daymark.companion.worker

import android.content.Context
import android.database.ContentObserver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.util.Log
import com.daymark.companion.DaymarkApp
import java.util.Collections

/**
 * 可开关的手机新截图自动同步监听器：
 * - 仅在用户显式打开开关后注册；
 * - 仅监听 Screenshots 目录下的新增图片，按 media ID 去重，避免重复推图；
 * - 仅在电脑局域网在线时静默推送，出门在外不偷跑流量。
 */
class ScreenshotObserver(private val context: Context) {
    private val seenIds = Collections.synchronizedSet(LinkedHashSet<Long>())
    private var registered = false

    private val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean, uri: Uri?) {
            super.onChange(selfChange, uri)
            checkLatestScreenshot()
        }
    }

    fun start() {
        if (registered) return
        try {
            // 先记住当前最新截图 ID，避免开启瞬间把老截图推给电脑
            latestScreenshotId()?.let { seenIds.add(it) }
            context.contentResolver.registerContentObserver(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                true,
                observer,
            )
            registered = true
            Log.i(TAG, "已开启手机新截图自动同步监听")
        } catch (e: Exception) {
            Log.w(TAG, "注册截图监听失败（可能缺少相册读取权限）", e)
        }
    }

    fun stop() {
        if (!registered) return
        runCatching { context.contentResolver.unregisterContentObserver(observer) }
        registered = false
        Log.i(TAG, "已停止手机新截图自动同步监听")
    }

    private fun latestScreenshotId(): Long? {
        return runCatching {
            val cols = arrayOf(
                MediaStore.Images.Media._ID,
                MediaStore.Images.Media.DISPLAY_NAME,
                MediaStore.Images.Media.RELATIVE_PATH,
            )
            context.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                cols,
                null,
                null,
                "${MediaStore.Images.Media.DATE_ADDED} DESC",
            )?.use { c ->
                while (c.moveToNext()) {
                    val name = c.getString(1).orEmpty().lowercase()
                    val rel = c.getString(2).orEmpty().lowercase()
                    if (rel.contains("screenshot") || name.contains("screenshot")) {
                        return@use c.getLong(0)
                    }
                }
                null
            }
        }.getOrNull()
    }

    private fun checkLatestScreenshot() {
        val app = context.applicationContext as? DaymarkApp ?: return
        if (!app.container.deviceStore.autoSyncScreenshots.value) return
        val conn = app.container.repository.connection.value
        if (!conn.online || conn.usingRemote) return // 仅局域网在线时静默推送

        val id = latestScreenshotId() ?: return
        if (!seenIds.add(id)) return
        if (seenIds.size > 64) {
            seenIds.iterator().let { if (it.hasNext()) { it.next(); it.remove() } }
        }
        val contentUri = Uri.withAppendedPath(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id.toString())
        app.container.transfers.enqueueUploads(
            uris = listOf(contentUri),
            nextAction = "screenshot",
            source = "screenshot",
        )
    }

    companion object {
        private const val TAG = "ScreenshotObserver"
    }
}
