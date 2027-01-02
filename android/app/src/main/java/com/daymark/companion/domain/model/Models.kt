package com.daymark.companion.domain.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

/** 统一业务结果类型，避免跨层传递裸异常或靠中文字符串判断状态。 */
sealed class AppResult<out T> {
    data class Success<T>(val data: T) : AppResult<T>()
    data class Failure(
        val code: String,
        val message: String,
        val httpStatus: Int = 0,
        val isNetworkError: Boolean = false,
    ) : AppResult<Nothing>() {
        val isAuthRevoked: Boolean get() = code == "AUTH_REVOKED" || httpStatus == 401
        val isPermissionDenied: Boolean get() = code == "PERMISSION_DENIED" || httpStatus == 403
    }
}

@Serializable
data class DevicePermissions(
    val files: Boolean = true,
    val clipboard: Boolean = true,
    val ocr: Boolean = true,
    val records: Boolean = true,
    val ai: Boolean = true,
    val remote: Boolean = false,
    val auto: Boolean = false,
    val browse: Boolean = false,
    val totp: Boolean = false,
)

/** 已配对的电脑档案（原生支持多台电脑 + 主局域网地址 + 备用远程地址）。 */
@Serializable
data class PairedPc(
    val pcId: String,
    val pcName: String,
    val deviceId: String,
    val deviceSecret: String,
    val lanHost: String,
    val lanPort: Int = 18689,
    val remoteBaseUrl: String = "",
    val wolMac: String = "",
    val permissions: DevicePermissions = DevicePermissions(),
    val pairedAtMs: Long = System.currentTimeMillis(),
) {
    val lanBaseUrl: String
        get() = "http://$lanHost:$lanPort"

    fun candidateBaseUrls(): List<String> = buildList {
        if (lanHost.isNotBlank()) add(lanBaseUrl)
        val cleanRemote = remoteBaseUrl.trim().trimEnd('/')
        if (cleanRemote.startsWith("http://") || cleanRemote.startsWith("https://")) {
            if (!contains(cleanRemote)) add(cleanRemote)
        }
    }
}

data class DiscoveredPc(
    val pcId: String,
    val pcName: String,
    val ip: String,
    val port: Int,
    val version: String,
)

@Serializable
data class PairingQrPayload(
    val v: Int = 1,
    val host: String = "",
    val port: Int = 18689,
    val code: String = "",
    @SerialName("pc_name") val pcName: String = "",
    @SerialName("pc_id") val pcId: String = "",
)

data class ConnectionSnapshot(
    val online: Boolean = false,
    val latencyMs: Int? = null,
    val activeEndpoint: String = "",
    val usingRemote: Boolean = false,
    val pcName: String = "",
    val version: String = "",
    val wolMac: String = "",
    val permissions: DevicePermissions = DevicePermissions(),
    val todoToday: Int = 0,
    val todoOverdue: Int = 0,
    val inboxPending: Int = 0,
    val sharedCount: Int = 0,
    val errorCode: String = "",
    val errorMessage: String = "",
)

data class SharedFileItem(
    val index: Int,
    val name: String,
    val size: Long,
)

data class ClipboardEntry(
    val text: String,
    val preview: String,
)

data class OcrResult(
    val text: String,
    val translated: String = "",
    val translateError: String = "",
    val engine: String = "",
    val savedTarget: String = "none",
)

data class TodoItem(
    val id: Long,
    val title: String,
    val notes: String = "",
    val done: Boolean = false,
    val priority: Int = 1,
    val tags: List<String> = emptyList(),
    val dueAt: Long? = null,
    val pinned: Boolean = false,
    val isPendingOffline: Boolean = false,
)

enum class TodoFilter(val apiValue: String, val label: String) {
    TODAY("today", "今日"),
    OVERDUE("overdue", "逾期"),
    UPCOMING("upcoming", "即将到来"),
    DONE("done", "已完成"),
}

data class InboxItem(
    val id: String,
    val title: String,
    val body: String,
    val source: String,
    val state: String,
    val createdAt: Long,
    val isPendingOffline: Boolean = false,
)

data class DevlogEntry(
    val id: Long,
    val day: String,
    val title: String,
    val content: String,
    val source: String,
    val wordCount: Int = 0,
)

data class DailyEntry(
    val id: Long,
    val day: String,
    val title: String,
    val content: String,
    val source: String,
    val createdAt: Long = 0L,
)

/** 通用分页结果容器（支持 hasMore 与可选 total 计数）。 */
data class PageResult<T>(
    val items: List<T>,
    val hasMore: Boolean = false,
    val total: Int? = null,
)

enum class TransferDirection { UPLOAD, DOWNLOAD }
enum class TransferStatus { QUEUED, RUNNING, DONE, FAILED, CANCELLED }

data class TransferTask(
    val id: String,
    val name: String,
    val direction: TransferDirection,
    val totalBytes: Long,
    val transferredBytes: Long = 0L,
    val speedBytesPerSec: Long = 0L,
    val status: TransferStatus = TransferStatus.QUEUED,
    val error: String = "",
    val savedUri: String = "",
) {
    val progress: Float
        get() = if (totalBytes > 0L) (transferredBytes.toFloat() / totalBytes).coerceIn(0f, 1f) else 0f
}

enum class RemoteAction(val apiValue: String, val label: String) {
    LOCK("lock", "锁定电脑"),
    SCREEN_OFF("screen_off", "关闭屏幕"),
    SLEEP("sleep", "电脑睡眠"),
    SHUTDOWN_NOW("shutdown_now", "立刻关机"),
    SHUTDOWN_DELAY("shutdown_delay", "定时关机"),
    SHUTDOWN_CANCEL("shutdown_cancel", "取消定时关机"),
    VOL_MUTE("vol_mute", "静音切换"),
    VOL_DOWN("vol_down", "音量减"),
    VOL_UP("vol_up", "音量加"),
    MEDIA_PLAY_PAUSE("media_play_pause", "播放 / 暂停"),
    MEDIA_PREV("media_prev", "上一曲"),
    MEDIA_NEXT("media_next", "下一曲"),
    SHOW_DESKTOP("show_desktop", "显示桌面"),
    SWITCH_WINDOW("switch_window", "切换窗口"),
    KEY_SPACE("key_space", "空格暂停"),
    KEY_LEFT("key_left", "快退 / 上页"),
    KEY_RIGHT("key_right", "快进 / 下页"),
    KEY_ESC("key_esc", "退出全屏"),
    KEY_ENTER("key_enter", "回车确认"),
    KEY_F11("key_f11", "切换全屏"),
}

data class PcSysInfo(
    val cpuPercent: Int? = null,
    val memPercent: Int? = null,
    val memUsedGb: Double? = null,
    val memTotalGb: Double? = null,
    val diskFreeGb: Double? = null,
    val diskTotalGb: Double? = null,
    val uptimeSec: Long? = null,
    val activeWindow: String = "",
    val wolMac: String = "",
)

data class ScreenPreview(
    val imageB64: String,
    val width: Int = 0,
    val height: Int = 0,
    val bytes: Int = 0,
    val ts: Long = 0L,
)

enum class AppThemeMode(val stored: String, val label: String) {
    SYSTEM("system", "跟随系统"),
    LIGHT("light", "浅色"),
    DARK("dark", "深色"),
}

// ---------- V2：笔记、随身 AI 知识库与状态看板 ----------

data class NoteFolder(
    val name: String,
    val count: Int = 0,
)

data class NoteSummary(
    val uid: String,
    val title: String,
    val folder: String = "",
    val tags: List<String> = emptyList(),
    val pinned: Boolean = false,
    val wordCount: Int = 0,
    val excerpt: String = "",
    val updatedAt: Long = 0L,
    val isOfflineFavorite: Boolean = false,
)

data class NoteDetail(
    val uid: String,
    val title: String,
    val body: String,
    val folder: String = "",
    val tags: List<String> = emptyList(),
    val pinned: Boolean = false,
    val wordCount: Int = 0,
    val createdAt: Long = 0L,
    val updatedAt: Long = 0L,
)

data class NotesPageResult(
    val items: List<NoteSummary>,
    val total: Int = 0,
    val hasMore: Boolean = false,
    val folders: List<NoteFolder> = emptyList(),
)

data class AiCitation(
    val ref: String = "",
    val source: String = "",
    val title: String = "",
    val snippet: String = "",
    val day: String = "",
)

data class AiToolEvent(
    val label: String,
    val status: String = "",
    val summary: String = "",
)

data class AiAskResponse(
    val jobId: String = "",
    val model: String = "",
    val noAiKey: Boolean = false,
    val message: String = "",
    val citations: List<AiCitation> = emptyList(),
    val totalMatched: Int = 0,
)

data class AiProposal(
    val id: String,
    val kind: String,
    val label: String,
    val title: String,
    val subtitle: String = "",
    val preview: String = "",
    val rawJson: String = "",
)

data class AiExecItemResult(
    val id: String,
    val ok: Boolean,
    val kind: String,
    val title: String,
    val detail: String = "",
    val error: String = "",
)

data class AiExecOutcome(
    val executed: Int = 0,
    val total: Int = 0,
    val results: List<AiExecItemResult> = emptyList(),
)

data class AiPollResult(
    val jobId: String,
    val text: String = "",
    val reasoning: String = "",
    val done: Boolean = false,
    val error: String = "",
    val stop: Boolean = false,
    val activity: String = "",
    val events: List<AiToolEvent> = emptyList(),
    val citations: List<AiCitation> = emptyList(),
    val proposals: List<AiProposal> = emptyList(),
    val model: String = "",
)

data class AiChatMessage(
    val id: String,
    val role: String, // "user" | "assistant"
    val content: String,
    val reasoning: String = "",
    val activity: String = "",
    val events: List<AiToolEvent> = emptyList(),
    val citations: List<AiCitation> = emptyList(),
    val proposals: List<AiProposal> = emptyList(),
    val execOutcome: AiExecOutcome? = null,
    val model: String = "",
    val isStreaming: Boolean = false,
    val error: String = "",
    val createdAt: Long = System.currentTimeMillis(),
)

data class AiChatSession(
    val id: String,
    val title: String,
    val pinned: Boolean = false,
    val createdAt: Long = System.currentTimeMillis(),
    val updatedAt: Long = System.currentTimeMillis(),
    val messages: List<AiChatMessage> = emptyList(),
)

data class MonitorStatusItem(
    val id: Long,
    val name: String,
    val type: String,
    val target: String,
    val state: String, // "up" | "down" | "degraded" | "paused" | "pending"
    val active: Boolean = true,
    val latencyMs: Double? = null,
    val msg: String = "",
    val uptime24h: Double? = null,
    val certDays: Int? = null,
    val hasIncident: Boolean = false,
)

data class MonitorsSummary(
    val total: Int = 0,
    val up: Int = 0,
    val down: Int = 0,
    val degraded: Int = 0,
    val paused: Int = 0,
    val expiringSoon: Int = 0,
    val items: List<MonitorStatusItem> = emptyList(),
)

data class MediaTaskStatusItem(
    val id: String,
    val kind: String,
    val tool: String,
    val status: String, // "queued" | "running" | "done" | "error" | "cancelled" | "interrupted"
    val percent: Int = 0,
    val error: String = "",
    val createdAt: Long = 0L,
    val finishedAt: Long = 0L,
)

data class MediaTasksSummary(
    val activeCount: Int = 0,
    val total: Int = 0,
    val items: List<MediaTaskStatusItem> = emptyList(),
)

data class DashboardAlert(
    val key: String,
    val level: String, // "error" | "warning"
    val kind: String,  // "monitor" | "cert" | "media"
    val title: String,
    val detail: String,
)

data class DashboardSnapshot(
    val ts: Long = 0L,
    val system: PcSysInfo = PcSysInfo(),
    val monitors: MonitorsSummary = MonitorsSummary(),
    val mediaTasks: MediaTasksSummary = MediaTasksSummary(),
    val alerts: List<DashboardAlert> = emptyList(),
    val alertDigest: String = "",
)

// ---------- M14：语音速记与智能分流 ----------

data class VoiceTriageResult(
    val target: String, // "todo" | "daily" | "inbox" | "note"
    val title: String,
    val content: String,
    val tags: String = "",
    val priority: Int = 1,
    val reason: String = "",
    val engine: String = "rules",
    val message: String = "",
)

// ---------- M18：自动化任务遥控 ----------

data class AutoRunSummary(
    val id: Long,
    val status: String,
    val trigger: String = "",
    val startedAt: Long = 0L,
    val finishedAt: Long = 0L,
    val summary: String = "",
    val error: String = "",
)

data class AutoTaskItem(
    val id: Long,
    val name: String,
    val goal: String = "",
    val enabled: Boolean = true,
    val scheduleLabel: String = "",
    val lastRun: Long = 0L,
    val lastStatus: String = "",
    val running: Boolean = false,
    val recentRuns: List<AutoRunSummary> = emptyList(),
)

// ---------- M19：授权目录只读浏览 ----------

data class BrowseRoot(
    val id: String,
    val name: String,
    val pathHint: String = "",
)

data class BrowseEntry(
    val name: String,
    val rel: String,
    val isDir: Boolean,
    val size: Long = 0L,
    val mtimeMs: Long = 0L,
    val ext: String = "",
)

data class BrowseListing(
    val root: BrowseRoot,
    val rel: String = "",
    val parentRel: String? = null,
    val total: Int = 0,
    val truncated: Boolean = false,
    val items: List<BrowseEntry> = emptyList(),
)

data class BrowseTextPreview(
    val name: String,
    val rel: String = "",
    val ext: String = "",
    val size: Long = 0L,
    val truncated: Boolean = false,
    val lines: Int = 0,
    val text: String = "",
)

// ---------- M20：指纹查 2FA 动态码（永不落盘） ----------

data class TotpAccountItem(
    val id: String,
    val title: String,
    val usernameMasked: String = "",
    val favorite: Boolean = false,
    val tags: List<String> = emptyList(),
)

data class TotpListResult(
    val hasVault: Boolean = false,
    val locked: Boolean = true,
    val items: List<TotpAccountItem> = emptyList(),
)

data class TotpCodeResult(
    val id: String,
    val code: String,
    val period: Int = 30,
    val remaining: Int = 0,
)

// ---------- M11：倒数日 / 纪念日 ----------

data class CountdownItem(
    val uid: String,
    val title: String,
    val day: String,
    val kind: String = "countdown",
    val repeat: String = "none",
    val lunar: Boolean = false,
    val lunarLabel: String = "",
    val nextDay: String = "",
    val daysUntil: Int? = null,
    val daysSince: Int? = null,
    val daysLeft: Int? = null,
    val note: String = "",
)

// ---------- 手机端首页聚合快照 ----------

data class WeekDayActivity(
    val day: String,
    val manual: Int = 0,
    val git: Int = 0,
    val todosDone: Int = 0,
) {
    val total: Int get() = manual + git + todosDone
}

data class HomeSnapshot(
    val loadedAtMs: Long = System.currentTimeMillis(),
    val todayTodos: List<TodoItem> = emptyList(),
    val overdueCount: Int = 0,
    val inboxItems: List<InboxItem> = emptyList(),
    val inboxTotal: Int = 0,
    val recentNotes: List<NoteSummary> = emptyList(),
    val dashboard: DashboardSnapshot? = null,
    val dailyCount: Int = 0,
    val countdowns: List<CountdownItem> = emptyList(),
    val weekSeries: List<WeekDayActivity> = emptyList(),
)
