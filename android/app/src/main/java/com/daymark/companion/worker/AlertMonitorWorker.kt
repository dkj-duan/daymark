package com.daymark.companion.worker

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import com.daymark.companion.DaymarkApp

/**
 * 后台周期巡检电脑状态与监控告警（15 分钟间隔，仅在开启告警通知且有已配对电脑时执行）。
 * 依托服务端 alert_digest 去重，同一异常状态仅提醒一次，绝不刷屏。
 */
class AlertMonitorWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val app = applicationContext as? DaymarkApp ?: return Result.success()
        val store = app.container.deviceStore
        if (!store.notifyOnAlerts.value || store.activePc() == null) {
            return Result.success()
        }
        runCatching {
            app.container.repository.fetchDashboard(notifyAlerts = true)
        }
        return Result.success()
    }
}
