package com.daymark.companion.data.local

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import com.daymark.companion.domain.model.AppThemeMode
import com.daymark.companion.domain.model.DevicePermissions
import com.daymark.companion.domain.model.PairedPc
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * 加密持久化已配对电脑列表（含 deviceSecret）、多端点配置及应用偏好。
 * 默认使用 Android Keystore AES256-GCM EncryptedSharedPreferences；
 * 若模拟器或个别 ROM Keystore 异常，记日志并安全降级为应用私有 prefs（不崩溃）。
 */
class SecureDeviceStore(context: Context) {
    private val json = Json {
        ignoreUnknownKeys = true
        encodeDefaults = true
    }

    private val prefs: SharedPreferences = createEncryptedPrefs(context)

    private val _pcs = MutableStateFlow(loadPcs())
    val pcs: StateFlow<List<PairedPc>> = _pcs.asStateFlow()

    private val _activePcId = MutableStateFlow(prefs.getString(KEY_ACTIVE_PC, "") ?: "")
    val activePcId: StateFlow<String> = _activePcId.asStateFlow()

    private val _autoSyncScreenshots = MutableStateFlow(prefs.getBoolean(KEY_AUTO_SCREENSHOT, false))
    val autoSyncScreenshots: StateFlow<Boolean> = _autoSyncScreenshots.asStateFlow()

    private val _themeMode = MutableStateFlow(loadThemeMode())
    val themeMode: StateFlow<AppThemeMode> = _themeMode.asStateFlow()

    private val _useDynamicColor = MutableStateFlow(prefs.getBoolean(KEY_DYNAMIC_COLOR, false))
    val useDynamicColor: StateFlow<Boolean> = _useDynamicColor.asStateFlow()

    private val _notifyOnTransferDone = MutableStateFlow(prefs.getBoolean(KEY_NOTIFY_TRANSFER, true))
    val notifyOnTransferDone: StateFlow<Boolean> = _notifyOnTransferDone.asStateFlow()

    private val _notifyOnSyncDone = MutableStateFlow(prefs.getBoolean(KEY_NOTIFY_SYNC, true))
    val notifyOnSyncDone: StateFlow<Boolean> = _notifyOnSyncDone.asStateFlow()

    private val _notifyOnAlerts = MutableStateFlow(prefs.getBoolean(KEY_NOTIFY_ALERTS, true))
    val notifyOnAlerts: StateFlow<Boolean> = _notifyOnAlerts.asStateFlow()

    fun activePc(): PairedPc? {
        val list = _pcs.value
        val id = _activePcId.value
        return list.firstOrNull { it.pcId == id } ?: list.firstOrNull()
    }

    fun upsertPc(pc: PairedPc, makeActive: Boolean = true) {
        val updated = _pcs.value.filterNot { it.pcId == pc.pcId } + pc
        savePcs(updated)
        if (makeActive || _activePcId.value.isBlank()) {
            setActivePc(pc.pcId)
        }
    }

    fun setActivePc(pcId: String) {
        prefs.edit().putString(KEY_ACTIVE_PC, pcId).apply()
        _activePcId.value = pcId
    }

    fun updateLanEndpoint(pcId: String, host: String, port: Int) {
        val list = _pcs.value.map {
            if (it.pcId == pcId) it.copy(lanHost = host, lanPort = port) else it
        }
        savePcs(list)
    }

    fun updateRemoteBaseUrl(pcId: String, remoteUrl: String) {
        val list = _pcs.value.map {
            if (it.pcId == pcId) it.copy(remoteBaseUrl = remoteUrl.trim()) else it
        }
        savePcs(list)
    }

    fun updateWolMac(pcId: String, mac: String) {
        val list = _pcs.value.map {
            if (it.pcId == pcId) it.copy(wolMac = mac.trim().uppercase()) else it
        }
        savePcs(list)
    }

    fun updatePermissions(
        pcId: String,
        permissions: DevicePermissions,
        pcName: String? = null,
        wolMac: String? = null,
    ) {
        val list = _pcs.value.map {
            if (it.pcId == pcId) {
                it.copy(
                    permissions = permissions,
                    pcName = pcName?.takeIf { n -> n.isNotBlank() } ?: it.pcName,
                    wolMac = wolMac?.takeIf { m -> m.isNotBlank() } ?: it.wolMac,
                )
            } else {
                it
            }
        }
        savePcs(list)
    }

    fun removePc(pcId: String) {
        val updated = _pcs.value.filterNot { it.pcId == pcId }
        savePcs(updated)
        if (_activePcId.value == pcId) {
            setActivePc(updated.firstOrNull()?.pcId ?: "")
        }
    }

    fun setAutoSyncScreenshots(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_AUTO_SCREENSHOT, enabled).apply()
        _autoSyncScreenshots.value = enabled
    }

    fun setThemeMode(mode: AppThemeMode) {
        prefs.edit().putString(KEY_THEME_MODE, mode.stored).apply()
        _themeMode.value = mode
    }

    fun setUseDynamicColor(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_DYNAMIC_COLOR, enabled).apply()
        _useDynamicColor.value = enabled
    }

    fun setNotifyOnTransferDone(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_NOTIFY_TRANSFER, enabled).apply()
        _notifyOnTransferDone.value = enabled
    }

    fun setNotifyOnSyncDone(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_NOTIFY_SYNC, enabled).apply()
        _notifyOnSyncDone.value = enabled
    }

    fun setNotifyOnAlerts(enabled: Boolean) {
        prefs.edit().putBoolean(KEY_NOTIFY_ALERTS, enabled).apply()
        _notifyOnAlerts.value = enabled
    }

    fun lastAlertDigest(): String = prefs.getString(KEY_LAST_ALERT_DIGEST, "") ?: ""

    fun saveLastAlertDigest(digest: String) {
        prefs.edit().putString(KEY_LAST_ALERT_DIGEST, digest).apply()
    }

    private fun savePcs(list: List<PairedPc>) {
        prefs.edit().putString(KEY_PCS_JSON, json.encodeToString(list)).apply()
        _pcs.value = list
    }

    private fun loadPcs(): List<PairedPc> {
        val raw = prefs.getString(KEY_PCS_JSON, null) ?: return emptyList()
        return try {
            json.decodeFromString<List<PairedPc>>(raw)
        } catch (e: Exception) {
            Log.w(TAG, "解析已配对电脑配置失败，重置空列表", e)
            emptyList()
        }
    }

    private fun loadThemeMode(): AppThemeMode {
        val stored = prefs.getString(KEY_THEME_MODE, AppThemeMode.SYSTEM.stored)
        return AppThemeMode.entries.firstOrNull { it.stored == stored } ?: AppThemeMode.SYSTEM
    }

    private fun createEncryptedPrefs(context: Context): SharedPreferences {
        return try {
            val masterKey = MasterKey.Builder(context)
                .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
                .build()
            EncryptedSharedPreferences.create(
                context,
                PREFS_NAME,
                masterKey,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
            )
        } catch (e: Exception) {
            Log.w(TAG, "EncryptedSharedPreferences 不可用，降级为私有 SharedPreferences", e)
            context.getSharedPreferences("${PREFS_NAME}_fallback", Context.MODE_PRIVATE)
        }
    }

    companion object {
        private const val TAG = "SecureDeviceStore"
        private const val PREFS_NAME = "daymark_companion_secure"
        private const val KEY_PCS_JSON = "paired_pcs_v1"
        private const val KEY_ACTIVE_PC = "active_pc_id"
        private const val KEY_AUTO_SCREENSHOT = "auto_sync_screenshots"
        private const val KEY_THEME_MODE = "theme_mode"
        private const val KEY_DYNAMIC_COLOR = "use_dynamic_color"
        private const val KEY_NOTIFY_TRANSFER = "notify_on_transfer_done"
        private const val KEY_NOTIFY_SYNC = "notify_on_sync_done"
        private const val KEY_NOTIFY_ALERTS = "notify_on_alerts"
        private const val KEY_LAST_ALERT_DIGEST = "last_alert_digest"
    }
}
