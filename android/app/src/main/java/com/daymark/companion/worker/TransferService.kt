package com.daymark.companion.worker

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import com.daymark.companion.DaymarkApp
import com.daymark.companion.MainActivity
import com.daymark.companion.R
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.SharedFileItem
import com.daymark.companion.domain.model.TransferDirection
import com.daymark.companion.domain.model.TransferStatus
import com.daymark.companion.domain.model.TransferTask
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import okhttp3.Call
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/** 全局传输状态中心（UI 与前台服务共享单一真相源）。 */
class TransferCoordinator(private val context: Context) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val _tasks = MutableStateFlow<List<TransferTask>>(emptyList())
    val tasks: StateFlow<List<TransferTask>> = _tasks.asStateFlow()

    private val runningCalls = ConcurrentHashMap<String, Call>()

    fun enqueueUploads(uris: List<Uri>, nextAction: String = "inbox", source: String = "app") {
        if (uris.isEmpty()) return
        val app = context.applicationContext as? DaymarkApp ?: return
        val pc = app.container.deviceStore.activePc() ?: return

        startForegroundSafely()
        val batchId = if (uris.size > 1) UUID.randomUUID().toString().take(12) else ""
        val batchTotal = uris.size
        val batchDone = AtomicInteger(0)
        val batchOk = AtomicInteger(0)
        val batchFail = AtomicInteger(0)

        uris.forEach { uri ->
            val id = UUID.randomUUID().toString().take(12)
            val name = queryDisplayName(uri)
            val task = TransferTask(
                id = id,
                name = name,
                direction = TransferDirection.UPLOAD,
                totalBytes = 0L,
                status = TransferStatus.QUEUED,
            )
            _tasks.update { listOf(task) + it.take(30) }

            scope.launch {
                updateTask(id) { it.copy(status = TransferStatus.RUNNING) }
                val res = app.container.api.uploadUri(
                    pc = pc,
                    uri = uri,
                    nextAction = nextAction,
                    source = source,
                    batchId = batchId,
                    batchTotal = batchTotal,
                    onCallReady = { call -> runningCalls[id] = call },
                    onProgress = { sent, total, bps ->
                        updateTask(id) {
                            it.copy(
                                transferredBytes = sent,
                                totalBytes = total,
                                speedBytesPerSec = bps,
                            )
                        }
                        TransferService.notifyProgress(context, id, name, sent, total, true)
                    },
                )
                runningCalls.remove(id)
                when (res) {
                    is AppResult.Success -> {
                        batchOk.incrementAndGet()
                        updateTask(id) {
                            it.copy(
                                status = TransferStatus.DONE,
                                transferredBytes = it.totalBytes.coerceAtLeast(1L),
                            )
                        }
                        if (batchTotal == 1 && app.container.deviceStore.notifyOnTransferDone.value) {
                            TransferService.notifyResult(
                                context = context,
                                title = "已发送到电脑",
                                message = name,
                                success = true,
                            )
                        }
                    }
                    is AppResult.Failure -> {
                        val cancelled = res.code == "CANCELLED"
                        if (!cancelled) batchFail.incrementAndGet()
                        updateTask(id) {
                            it.copy(
                                status = if (cancelled) TransferStatus.CANCELLED else TransferStatus.FAILED,
                                error = res.message,
                            )
                        }
                        if (batchTotal == 1 && !cancelled && app.container.deviceStore.notifyOnTransferDone.value) {
                            TransferService.notifyResult(
                                context = context,
                                title = "发送失败：$name",
                                message = res.message,
                                success = false,
                            )
                        }
                    }
                }
                if (batchTotal > 1 && batchDone.incrementAndGet() >= batchTotal && app.container.deviceStore.notifyOnTransferDone.value) {
                    val okCnt = batchOk.get()
                    val failCnt = batchFail.get()
                    if (okCnt > 0 || failCnt > 0) {
                        TransferService.notifyResult(
                            context = context,
                            title = if (failCnt == 0) "已发送 $okCnt 个文件到电脑" else "发送完成：成功 $okCnt，失败 $failCnt",
                            message = if (nextAction in listOf("image_work", "pdf_work", "media_work")) {
                                "已在电脑端合并加入对应工作台"
                            } else {
                                "已在电脑端合并收件"
                            },
                            success = failCnt == 0,
                        )
                    }
                }
                stopForegroundIfIdle()
            }
        }
    }

    fun enqueueDownload(item: SharedFileItem) {
        enqueueDownloadInternal(name = item.name, expectedSize = item.size) { app, pc, onCall, onProg ->
            app.container.api.downloadSharedFile(pc = pc, item = item, onCallReady = onCall, onProgress = onProg)
        }
    }

    fun enqueueBrowseDownload(rootId: String, rel: String, name: String, size: Long) {
        enqueueDownloadInternal(name = name, expectedSize = size) { app, pc, onCall, onProg ->
            app.container.api.downloadBrowseFile(
                pc = pc,
                rootId = rootId,
                rel = rel,
                fileName = name,
                expectedSize = size,
                onCallReady = onCall,
                onProgress = onProg,
            )
        }
    }

    private fun enqueueDownloadInternal(
        name: String,
        expectedSize: Long,
        runner: suspend (
            app: DaymarkApp,
            pc: com.daymark.companion.domain.model.PairedPc,
            onCallReady: (Call) -> Unit,
            onProgress: (Long, Long, Long) -> Unit,
        ) -> AppResult<String>,
    ) {
        val app = context.applicationContext as? DaymarkApp ?: return
        val pc = app.container.deviceStore.activePc() ?: return

        startForegroundSafely()
        val id = UUID.randomUUID().toString().take(12)
        val task = TransferTask(
            id = id,
            name = name,
            direction = TransferDirection.DOWNLOAD,
            totalBytes = expectedSize,
            status = TransferStatus.RUNNING,
        )
        _tasks.update { listOf(task) + it.take(30) }

        scope.launch {
            val res = runner(
                app,
                pc,
                { call -> runningCalls[id] = call },
                { done, total, bps ->
                    updateTask(id) {
                        it.copy(transferredBytes = done, totalBytes = total, speedBytesPerSec = bps)
                    }
                    TransferService.notifyProgress(context, id, name, done, total, false)
                },
            )
            runningCalls.remove(id)
            when (res) {
                is AppResult.Success -> {
                    updateTask(id) {
                        it.copy(
                            status = TransferStatus.DONE,
                            transferredBytes = it.totalBytes,
                            savedUri = res.data,
                        )
                    }
                    if (app.container.deviceStore.notifyOnTransferDone.value) {
                        TransferService.notifyResult(
                            context = context,
                            title = "下载完成",
                            message = "$name · 已保存到下载/Daymark",
                            success = true,
                            contentUri = res.data,
                        )
                    }
                }
                is AppResult.Failure -> {
                    val cancelled = res.code == "CANCELLED"
                    updateTask(id) {
                        it.copy(
                            status = if (cancelled) TransferStatus.CANCELLED else TransferStatus.FAILED,
                            error = res.message,
                        )
                    }
                    if (!cancelled && app.container.deviceStore.notifyOnTransferDone.value) {
                        TransferService.notifyResult(
                            context = context,
                            title = "下载失败：$name",
                            message = res.message,
                            success = false,
                        )
                    }
                }
            }
            stopForegroundIfIdle()
        }
    }

    fun cancel(taskId: String) {
        runningCalls.remove(taskId)?.cancel()
        updateTask(taskId) { it.copy(status = TransferStatus.CANCELLED, error = "已取消") }
        stopForegroundIfIdle()
    }

    fun cancelAllActive() {
        val activeIds = runningCalls.keys().toList()
        activeIds.forEach { id -> runningCalls.remove(id)?.cancel() }
        _tasks.update { list ->
            list.map {
                if (it.status == TransferStatus.RUNNING || it.status == TransferStatus.QUEUED) {
                    it.copy(status = TransferStatus.CANCELLED, error = "已取消")
                } else {
                    it
                }
            }
        }
        stopForegroundIfIdle()
    }

    fun clearFinished() {
        _tasks.update { list ->
            list.filter { it.status == TransferStatus.RUNNING || it.status == TransferStatus.QUEUED }
        }
    }

    private fun updateTask(id: String, transform: (TransferTask) -> TransferTask) {
        _tasks.update { list -> list.map { if (it.id == id) transform(it) else it } }
    }

    private fun startForegroundSafely() {
        runCatching {
            val intent = Intent(context, TransferService::class.java)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }
    }

    private fun stopForegroundIfIdle() {
        val active = _tasks.value.any { it.status == TransferStatus.RUNNING || it.status == TransferStatus.QUEUED }
        if (!active) {
            runCatching { context.stopService(Intent(context, TransferService::class.java)) }
        }
    }

    private fun queryDisplayName(uri: Uri): String {
        return runCatching {
            context.contentResolver.query(uri, null, null, null, null)?.use { c ->
                val idx = c.getColumnIndex(android.provider.OpenableColumns.DISPLAY_NAME)
                if (c.moveToFirst() && idx >= 0) c.getString(idx) else null
            }
        }.getOrNull()?.takeIf { it.isNotBlank() } ?: uri.lastPathSegment ?: "文件"
    }
}

/** 后台文件传输前台服务：分层通知渠道、支持通知栏直接取消、结果提醒与点击打开。 */
class TransferService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        ensureChannels(this)
        if (intent?.action == ACTION_CANCEL_TRANSFER) {
            val app = applicationContext as? DaymarkApp
            val taskId = intent.getStringExtra(EXTRA_TASK_ID).orEmpty()
            if (taskId.isNotBlank()) {
                app?.container?.transfers?.cancel(taskId)
            } else {
                app?.container?.transfers?.cancelAllActive()
            }
            return START_NOT_STICKY
        }
        val notif = buildProgressNotification(this, "", "正在与日迹电脑传输文件…", 0, 0, true)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            ServiceCompat.startForeground(
                this,
                NOTIF_PROGRESS_ID,
                notif,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
            )
        } else {
            startForeground(NOTIF_PROGRESS_ID, notif)
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    companion object {
        const val CHANNEL_PROGRESS = "daymark_transfer"
        const val CHANNEL_RESULT = "daymark_transfer_result"
        const val CHANNEL_SYNC = "daymark_sync"
        const val CHANNEL_ALERTS = "daymark_alerts"

        const val ACTION_CANCEL_TRANSFER = "com.daymark.companion.ACTION_CANCEL_TRANSFER"
        private const val EXTRA_TASK_ID = "task_id"

        private const val NOTIF_PROGRESS_ID = 18689
        private const val NOTIF_SYNC_ID = 18690
        private const val NOTIF_ALERT_ID = 18691
        private val resultIdSeq = AtomicInteger(18700)

        fun ensureChannels(context: Context) {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                val nm = context.getSystemService(NotificationManager::class.java)
                if (nm.getNotificationChannel(CHANNEL_PROGRESS) == null) {
                    nm.createNotificationChannel(
                        NotificationChannel(
                            CHANNEL_PROGRESS,
                            "文件传输进度",
                            NotificationManager.IMPORTANCE_LOW,
                        ).apply {
                            description = "上传和下载文件时的静默进度条"
                            setShowBadge(false)
                        }
                    )
                }
                if (nm.getNotificationChannel(CHANNEL_RESULT) == null) {
                    nm.createNotificationChannel(
                        NotificationChannel(
                            CHANNEL_RESULT,
                            "传输完成与异常提醒",
                            NotificationManager.IMPORTANCE_DEFAULT,
                        ).apply {
                            description = "文件发送或下载完成、失败时弹出提醒"
                        }
                    )
                }
                if (nm.getNotificationChannel(CHANNEL_SYNC) == null) {
                    nm.createNotificationChannel(
                        NotificationChannel(
                            CHANNEL_SYNC,
                            "离线队列自动补传",
                            NotificationManager.IMPORTANCE_LOW,
                        ).apply {
                            description = "恢复连接后静默同步离线记录的汇总提醒"
                            setShowBadge(false)
                        }
                    )
                }
                if (nm.getNotificationChannel(CHANNEL_ALERTS) == null) {
                    nm.createNotificationChannel(
                        NotificationChannel(
                            CHANNEL_ALERTS,
                            "站点故障与任务告警",
                            NotificationManager.IMPORTANCE_HIGH,
                        ).apply {
                            description = "电脑站点监控故障、证书临期或后台媒体任务异常提醒"
                        }
                    )
                }
            }
        }

        fun areNotificationsEnabled(context: Context): Boolean {
            return NotificationManagerCompat.from(context).areNotificationsEnabled()
        }

        fun openSystemNotificationSettings(context: Context) {
            runCatching {
                val intent = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).apply {
                        putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
                    }
                } else {
                    Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS).apply {
                        data = Uri.fromParts("package", context.packageName, null)
                    }
                }
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                context.startActivity(intent)
            }
        }

        fun notifyProgress(
            context: Context,
            taskId: String,
            name: String,
            done: Long,
            total: Long,
            isUpload: Boolean,
        ) {
            runCatching {
                ensureChannels(context)
                val nm = context.getSystemService(NotificationManager::class.java)
                val pct = if (total > 0) ((done * 100) / total).toInt().coerceIn(0, 100) else 0
                val title = if (isUpload) "正在发给电脑：$name" else "正在下载：$name"
                nm.notify(
                    NOTIF_PROGRESS_ID,
                    buildProgressNotification(context, taskId, title, pct, 100, total <= 0),
                )
            }
        }

        fun notifyResult(
            context: Context,
            title: String,
            message: String,
            success: Boolean,
            contentUri: String = "",
        ) {
            if (!areNotificationsEnabled(context)) return
            runCatching {
                ensureChannels(context)
                val clickIntent = if (contentUri.startsWith("content://")) {
                    Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(Uri.parse(contentUri), "*/*")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                } else {
                    Intent(context, MainActivity::class.java)
                }
                val pi = PendingIntent.getActivity(
                    context,
                    resultIdSeq.incrementAndGet(),
                    clickIntent,
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                val notif = NotificationCompat.Builder(context, CHANNEL_RESULT)
                    .setSmallIcon(R.drawable.ic_stat_daymark)
                    .setContentTitle(title)
                    .setContentText(message)
                    .setStyle(NotificationCompat.BigTextStyle().bigText(message))
                    .setAutoCancel(true)
                    .setCategory(if (success) NotificationCompat.CATEGORY_STATUS else NotificationCompat.CATEGORY_ERROR)
                    .setPriority(if (success) NotificationCompat.PRIORITY_DEFAULT else NotificationCompat.PRIORITY_HIGH)
                    .setContentIntent(pi)
                    .build()
                context.getSystemService(NotificationManager::class.java)
                    .notify(resultIdSeq.incrementAndGet(), notif)
            }
        }

        fun notifySyncComplete(context: Context, count: Int) {
            if (count <= 0 || !areNotificationsEnabled(context)) return
            runCatching {
                ensureChannels(context)
                val pi = PendingIntent.getActivity(
                    context,
                    NOTIF_SYNC_ID,
                    Intent(context, MainActivity::class.java),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                val notif = NotificationCompat.Builder(context, CHANNEL_SYNC)
                    .setSmallIcon(R.drawable.ic_stat_daymark)
                    .setContentTitle("离线记录已同步")
                    .setContentText("已自动向电脑补传 $count 条待同步记录")
                    .setAutoCancel(true)
                    .setContentIntent(pi)
                    .build()
                context.getSystemService(NotificationManager::class.java)
                    .notify(NOTIF_SYNC_ID, notif)
            }
        }

        fun notifyAlert(context: Context, title: String, message: String) {
            if (!areNotificationsEnabled(context)) return
            runCatching {
                ensureChannels(context)
                val intent = Intent(context, MainActivity::class.java).apply {
                    putExtra(MainActivity.EXTRA_OPEN_DEST, MainActivity.DEST_DASHBOARD)
                    addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
                }
                val pi = PendingIntent.getActivity(
                    context,
                    NOTIF_ALERT_ID,
                    intent,
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                val notif = NotificationCompat.Builder(context, CHANNEL_ALERTS)
                    .setSmallIcon(R.drawable.ic_stat_daymark)
                    .setContentTitle(title)
                    .setContentText(message)
                    .setStyle(NotificationCompat.BigTextStyle().bigText(message))
                    .setAutoCancel(true)
                    .setCategory(NotificationCompat.CATEGORY_ALARM)
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setContentIntent(pi)
                    .build()
                context.getSystemService(NotificationManager::class.java)
                    .notify(NOTIF_ALERT_ID, notif)
            }
        }

        private fun buildProgressNotification(
            context: Context,
            taskId: String,
            title: String,
            progress: Int,
            max: Int,
            indeterminate: Boolean,
        ): Notification {
            val pi = PendingIntent.getActivity(
                context,
                0,
                Intent(context, MainActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val cancelIntent = Intent(context, TransferService::class.java).apply {
                action = ACTION_CANCEL_TRANSFER
                putExtra(EXTRA_TASK_ID, taskId)
            }
            val cancelPi = PendingIntent.getService(
                context,
                1,
                cancelIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val sub = if (indeterminate) "准备中…" else "$progress%"
            return NotificationCompat.Builder(context, CHANNEL_PROGRESS)
                .setSmallIcon(R.drawable.ic_stat_daymark)
                .setContentTitle(title)
                .setSubText(sub)
                .setContentIntent(pi)
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .setProgress(max, progress, indeterminate)
                .addAction(0, "取消", cancelPi)
                .build()
        }
    }
}
