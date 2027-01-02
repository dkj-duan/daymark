package com.daymark.companion

import android.app.Application
import com.daymark.companion.data.local.AppDatabase
import com.daymark.companion.data.local.SecureDeviceStore
import com.daymark.companion.data.remote.CompanionApi
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.worker.ScreenshotObserver
import com.daymark.companion.worker.TransferCoordinator
import com.daymark.companion.worker.TransferService

/** 显式依赖容器：无重框架反射开销，便于单元测试与 V2/V3 扩展。 */
class AppContainer(app: Application) {
    val deviceStore = SecureDeviceStore(app)
    val database = AppDatabase.build(app)
    val api = CompanionApi(app)
    val repository = CompanionRepository(app, deviceStore, api, database)
    val transfers = TransferCoordinator(app)
    val screenshotObserver = ScreenshotObserver(app)
}

class DaymarkApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
        TransferService.ensureChannels(this)
        if (container.deviceStore.autoSyncScreenshots.value) {
            container.screenshotObserver.start()
        }
        if (container.deviceStore.notifyOnAlerts.value) {
            container.repository.scheduleAlertMonitor()
        }
    }
}
