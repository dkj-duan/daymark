package com.daymark.companion.worker

import android.content.Context
import android.util.Log
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.daymark.companion.DaymarkApp

/** 后台补传 Room 离线暂存队列（带指数退避与 client_id 幂等保护）。 */
class SyncWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val app = applicationContext as? DaymarkApp ?: return Result.failure()
        return try {
            val synced = app.container.repository.drainOfflineQueue()
            Log.i("SyncWorker", "离线队列补传完成：$synced 条")
            if (synced > 0 && app.container.deviceStore.notifyOnSyncDone.value) {
                TransferService.notifySyncComplete(applicationContext, synced)
            }
            val remaining = app.container.database.offlineOpDao().listAll().size
            if (remaining > 0) Result.retry() else Result.success()
        } catch (e: Exception) {
            Log.w("SyncWorker", "离线队列补传异常，稍后重试", e)
            Result.retry()
        }
    }
}
