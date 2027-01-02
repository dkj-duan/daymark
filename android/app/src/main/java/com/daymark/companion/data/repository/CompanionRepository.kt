package com.daymark.companion.data.repository

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import com.daymark.companion.data.local.AppDatabase
import com.daymark.companion.data.local.CachedInboxEntity
import com.daymark.companion.data.local.CachedNoteEntity
import com.daymark.companion.data.local.CachedTodoEntity
import com.daymark.companion.data.local.OfflineOpEntity
import com.daymark.companion.data.local.SecureDeviceStore
import com.daymark.companion.data.remote.CompanionApi
import com.daymark.companion.data.remote.LanDiscovery
import com.daymark.companion.data.remote.SseStreamEnd
import com.daymark.companion.data.remote.WolSender
import com.daymark.companion.domain.model.AiAskResponse
import com.daymark.companion.domain.model.AiChatSession
import com.daymark.companion.domain.model.AiExecOutcome
import com.daymark.companion.domain.model.AiPollResult
import com.daymark.companion.domain.model.AiProposal
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.AutoTaskItem
import com.daymark.companion.domain.model.BrowseListing
import com.daymark.companion.domain.model.BrowseRoot
import com.daymark.companion.domain.model.BrowseTextPreview
import com.daymark.companion.domain.model.ClipboardEntry
import com.daymark.companion.domain.model.ConnectionSnapshot
import com.daymark.companion.domain.model.CountdownItem
import com.daymark.companion.domain.model.DailyEntry
import com.daymark.companion.domain.model.DashboardSnapshot
import com.daymark.companion.domain.model.DevlogEntry
import com.daymark.companion.domain.model.DiscoveredPc
import com.daymark.companion.domain.model.HomeSnapshot
import com.daymark.companion.domain.model.InboxItem
import com.daymark.companion.domain.model.NoteDetail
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
import com.daymark.companion.domain.model.TotpCodeResult
import com.daymark.companion.domain.model.TotpListResult
import com.daymark.companion.domain.model.VoiceTriageResult
import com.daymark.companion.worker.AlertMonitorWorker
import com.daymark.companion.worker.SyncWorker
import com.daymark.companion.worker.TransferService
import com.daymark.companion.widget.CountdownWidgetProvider
import com.daymark.companion.widget.TodoWidgetProvider
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import android.graphics.Bitmap
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import java.util.UUID
import java.util.concurrent.TimeUnit

/**
 * 业务仓储层：
 * - 统一协调远端 API、本地加密设备档案、Room 离线缓存与 WorkManager 补传队列；
 * - 写操作（待办 / 收件箱 / 日报 / 剪贴板）在断网时自动落本地队列，附带 client_id 保证恢复后幂等无重复。
 */
class CompanionRepository(
    private val context: Context,
    val store: SecureDeviceStore,
    val api: CompanionApi,
    private val db: AppDatabase,
) {
    private val _connection = MutableStateFlow(ConnectionSnapshot())
    val connection: StateFlow<ConnectionSnapshot> = _connection.asStateFlow()

    /** 全局及分域数据版本脉冲：SSE 实时推送按变更域精准触发静默 SWR 刷新（零骨架闪屏、零多余请求）。 */
    private val _dataRevision = MutableStateFlow(0L)
    val dataRevision: StateFlow<Long> = _dataRevision.asStateFlow()

    private val _homeRevision = MutableStateFlow(0L)
    val homeRevision: StateFlow<Long> = _homeRevision.asStateFlow()

    private val _transferRevision = MutableStateFlow(0L)
    val transferRevision: StateFlow<Long> = _transferRevision.asStateFlow()

    private val _todoRevision = MutableStateFlow(0L)
    val todoRevision: StateFlow<Long> = _todoRevision.asStateFlow()

    private val _recordsRevision = MutableStateFlow(0L)
    val recordsRevision: StateFlow<Long> = _recordsRevision.asStateFlow()

    private val _dashboardRevision = MutableStateFlow(0L)
    val dashboardRevision: StateFlow<Long> = _dashboardRevision.asStateFlow()

    private val _autoRevision = MutableStateFlow(0L)
    val autoRevision: StateFlow<Long> = _autoRevision.asStateFlow()

    private val _sseConnected = MutableStateFlow(false)
    val sseConnected: StateFlow<Boolean> = _sseConnected.asStateFlow()

    private val sseJson = Json { ignoreUnknownKeys = true }
    private val realtimeScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var sseJob: Job? = null
    private var sseForeground = false
    private val recentAlertKeys = LinkedHashSet<String>()
    private val widgetPrefs by lazy {
        context.getSharedPreferences("daymark_widget_cache", Context.MODE_PRIVATE)
    }
    private val _seenInboxPending = MutableStateFlow(
        context.getSharedPreferences("daymark_widget_cache", Context.MODE_PRIVATE)
            .getInt("seen_inbox_pending", 0)
    )
    private val _unreadInboxBadge = MutableStateFlow(0)
    val unreadInboxBadge: StateFlow<Int> = _unreadInboxBadge.asStateFlow()

    private fun updateConnectionState(next: ConnectionSnapshot) {
        _connection.value = next
        syncInboxBadge(next.inboxPending)
    }

    private fun syncInboxBadge(currentPending: Int) {
        val pending = currentPending.coerceAtLeast(0)
        var seen = _seenInboxPending.value
        if (pending < seen) {
            seen = pending
            _seenInboxPending.value = seen
            widgetPrefs.edit().putInt("seen_inbox_pending", seen).apply()
        }
        _unreadInboxBadge.value = (pending - seen).coerceAtLeast(0)
    }

    /** 进入「记录 → 收件箱」查看后将当前待整理条数标为已读，红点立刻消失；仅当有新收件到达时再次亮起。 */
    fun markInboxSeen(pendingCount: Int = _connection.value.inboxPending) {
        val seen = pendingCount.coerceAtLeast(0)
        _seenInboxPending.value = seen
        widgetPrefs.edit().putInt("seen_inbox_pending", seen).apply()
        _unreadInboxBadge.value = 0
    }

    fun bumpDataRevision() {
        _dataRevision.value = _dataRevision.value + 1L
        _homeRevision.value = _homeRevision.value + 1L
        _transferRevision.value = _transferRevision.value + 1L
        _todoRevision.value = _todoRevision.value + 1L
        _recordsRevision.value = _recordsRevision.value + 1L
        _dashboardRevision.value = _dashboardRevision.value + 1L
        _autoRevision.value = _autoRevision.value + 1L
    }

    /** 前台启动单一 SSE 实时推送长连接（指数退避重连，旧版电脑 404 时自动降级不报错）。 */
    fun startRealtimeSync() {
        sseForeground = true
        if (sseJob?.isActive == true) return
        val pc = store.activePc() ?: return
        sseJob = realtimeScope.launch {
            var backoffMs = 1000L
            while (isActive && sseForeground) {
                val targetPc = store.activePc()
                if (targetPc == null) {
                    _sseConnected.value = false
                    break
                }
                var sawConnected = false
                val end = api.streamEvents(
                    pc = targetPc,
                    onConnected = {
                        sawConnected = true
                        backoffMs = 1000L
                        _sseConnected.value = true
                    },
                    onEvent = { ev ->
                        when (ev.event) {
                            "connected" -> {
                                sawConnected = true
                                backoffMs = 1000L
                                _sseConnected.value = true
                            }
                            "change" -> {
                                val domains = runCatching {
                                    sseJson.parseToJsonElement(ev.data).jsonObject["domains"]
                                        ?.jsonArray
                                        ?.mapNotNull { el ->
                                            runCatching { el.jsonPrimitive.content.trim().lowercase() }
                                                .getOrNull()
                                                ?.takeIf { it.isNotEmpty() }
                                        }
                                        ?.toSet()
                                        .orEmpty()
                                }.getOrDefault(emptySet())
                                if (domains.isNotEmpty()) {
                                    handleRemoteDomainsChanged(domains)
                                }
                            }
                            "alert" -> {
                                handleRealtimeAlert(ev.data)
                            }
                        }
                    },
                )
                _sseConnected.value = false
                if (!isActive || !sseForeground) break
                when (end) {
                    is SseStreamEnd.Cancelled -> break
                    is SseStreamEnd.HttpError -> {
                        if (end.code == 401) break
                        // 旧版电脑尚未重启加载 SSE 接口（404）：长退避等待，期间各页面走温和兜底刷新
                        delay(if (end.code == 404) 60_000L else backoffMs)
                    }
                    is SseStreamEnd.Completed, is SseStreamEnd.NetworkError -> {
                        if (sawConnected) {
                            // 刚断线先快探一次是否已恢复
                            delay(1000L)
                            backoffMs = 2000L
                        } else {
                            delay(backoffMs)
                            backoffMs = (backoffMs * 2L).coerceAtMost(15_000L)
                        }
                    }
                }
            }
            _sseConnected.value = false
        }
    }

    /** 退到后台立即释放 SSE 长连接，零后台耗电。 */
    fun stopRealtimeSync() {
        sseForeground = false
        sseJob?.cancel()
        sseJob = null
        _sseConnected.value = false
    }

    /** 切换活跃电脑或新配对电脑后重绑 SSE 连接到目标主机。 */
    fun restartRealtimeSyncIfActive() {
        if (!sseForeground) return
        sseJob?.cancel()
        sseJob = null
        _sseConnected.value = false
        startRealtimeSync()
    }

    private fun handleRemoteDomainsChanged(domains: Set<String>) {
        var touchHome = false
        if ("clipboard" in domains || "shared" in domains || "status" in domains) {
            _transferRevision.value = _transferRevision.value + 1L
            if ("shared" in domains || "status" in domains) touchHome = true
        }
        if ("todos" in domains) {
            todoPageCache.clear()
            TodoWidgetProvider.requestRefresh(context)
            _todoRevision.value = _todoRevision.value + 1L
            touchHome = true
        }
        if ("inbox" in domains || "daily" in domains || "notes" in domains || "devlog" in domains) {
            if ("inbox" in domains) inboxPageCache = null
            if ("daily" in domains) dailyCache = null
            if ("notes" in domains) notesPageCache = null
            if ("devlog" in domains) devlogPageCache = null
            _recordsRevision.value = _recordsRevision.value + 1L
            if ("inbox" in domains || "daily" in domains || "notes" in domains) touchHome = true
        }
        if ("dashboard" in domains || "status" in domains) {
            _dashboardRevision.value = _dashboardRevision.value + 1L
            touchHome = true
        }
        if ("auto" in domains) {
            autoTasksCache = null
            _autoRevision.value = _autoRevision.value + 1L
        }
        if ("countdowns" in domains) {
            CountdownWidgetProvider.requestRefresh(context)
            touchHome = true
        }
        if (touchHome) {
            _homeRevision.value = _homeRevision.value + 1L
        }
    }

    private fun handleRealtimeAlert(rawJson: String) {
        if (!store.notifyOnAlerts.value) return
        val obj = runCatching { sseJson.parseToJsonElement(rawJson).jsonObject }.getOrNull() ?: return
        val key = runCatching { obj["key"]?.jsonPrimitive?.content.orEmpty() }.getOrDefault("")
        val title = runCatching { obj["title"]?.jsonPrimitive?.content.orEmpty() }.getOrDefault("")
        val detail = runCatching { obj["detail"]?.jsonPrimitive?.content.orEmpty() }.getOrDefault("")
        if (title.isBlank()) return
        synchronized(recentAlertKeys) {
            if (key.isNotBlank() && !recentAlertKeys.add(key)) return
            if (recentAlertKeys.size > 64) {
                val first = recentAlertKeys.firstOrNull()
                if (first != null) recentAlertKeys.remove(first)
            }
        }
        TransferService.notifyAlert(
            context = context,
            title = title,
            message = detail.ifBlank { "来自电脑端日迹实时提醒" },
        )
    }

    /** 拉取笔记内嵌图片（走电脑端鉴权只读接口与 24MB 内存 LRU）。 */
    suspend fun loadNoteImage(rawUrl: String): Bitmap? {
        val pc = store.activePc() ?: return null
        return api.fetchNoteImage(pc, rawUrl)
    }

    /** 拉取倒数日/纪念日（供桌面倒数日小组件与首页使用，自动缓存供断网展示）。 */
    suspend fun fetchCountdowns(limit: Int = 12): Pair<List<CountdownItem>, Boolean> {
        val pc = store.activePc()
        if (pc != null) {
            when (val r = api.fetchCountdowns(pc, limit = limit)) {
                is AppResult.Success -> {
                    saveCachedCountdownsLocal(r.data)
                    return r.data to true
                }
                is AppResult.Failure -> Unit
            }
        }
        return loadCachedCountdownsLocal() to false
    }

    private fun saveCachedCountdownsLocal(items: List<CountdownItem>) {
        val raw = buildJsonObject {
            putJsonArray("items") {
                items.take(12).forEach { c ->
                    addJsonObject {
                        put("uid", c.uid)
                        put("title", c.title)
                        put("day", c.day)
                        put("kind", c.kind)
                        put("repeat", c.repeat)
                        put("lunar", c.lunar)
                        put("lunar_label", c.lunarLabel)
                        put("next_day", c.nextDay)
                        if (c.daysUntil != null) put("days_until", c.daysUntil)
                        if (c.daysSince != null) put("days_since", c.daysSince)
                        if (c.daysLeft != null) put("days_left", c.daysLeft)
                        put("note", c.note)
                    }
                }
            }
        }.toString()
        widgetPrefs.edit().putString("countdowns_json", raw).apply()
    }

    fun loadCachedCountdownsLocal(): List<CountdownItem> {
        val raw = widgetPrefs.getString("countdowns_json", null) ?: return emptyList()
        return runCatching {
            sseJson.parseToJsonElement(raw).jsonObject["items"]?.jsonArray?.map { el ->
                val o = el.jsonObject
                CountdownItem(
                    uid = o["uid"]?.jsonPrimitive?.content.orEmpty(),
                    title = o["title"]?.jsonPrimitive?.content.orEmpty().ifBlank { "倒数日" },
                    day = o["day"]?.jsonPrimitive?.content.orEmpty(),
                    kind = o["kind"]?.jsonPrimitive?.content.orEmpty().ifBlank { "countdown" },
                    repeat = o["repeat"]?.jsonPrimitive?.content.orEmpty().ifBlank { "none" },
                    lunar = o["lunar"]?.jsonPrimitive?.booleanOrNull ?: false,
                    lunarLabel = o["lunar_label"]?.jsonPrimitive?.content.orEmpty(),
                    nextDay = o["next_day"]?.jsonPrimitive?.content.orEmpty(),
                    daysUntil = o["days_until"]?.jsonPrimitive?.intOrNull,
                    daysSince = o["days_since"]?.jsonPrimitive?.intOrNull,
                    daysLeft = o["days_left"]?.jsonPrimitive?.intOrNull,
                    note = o["note"]?.jsonPrimitive?.content.orEmpty(),
                )
            }.orEmpty()
        }.getOrDefault(emptyList())
    }

    // ---- 会话级内存缓存（切页 / 切筛选秒显不重复刷，仅下拉刷新或切换主机时重建）----
    private var cachePcId: String = ""
    private var transferCacheLoaded: Boolean = false
    private var cachedSharedFiles: List<SharedFileItem> = emptyList()
    private var cachedClips: List<ClipboardEntry> = emptyList()
    private val todoPageCache = mutableMapOf<TodoFilter, Pair<PageResult<TodoItem>, Boolean>>()
    private var inboxPageCache: Pair<PageResult<InboxItem>, Boolean>? = null
    private var dailyCache: List<DailyEntry>? = null
    private var devlogPageCache: Pair<PageResult<DevlogEntry>, Int>? = null
    private var notesPageCache: Pair<NotesPageResult, Int>? = null
    private var dashboardCache: DashboardSnapshot? = null
    private var sysInfoCache: PcSysInfo? = null
    private var activeAiSessionCache: AiChatSession? = null
    private var aiSessionsListCache: List<AiChatSession>? = null
    private var autoTasksCache: List<AutoTaskItem>? = null
    private var browseRootsCache: List<BrowseRoot>? = null
    private var homeSnapshotCache: HomeSnapshot? = null

    private fun ensureCacheForActivePc(): String {
        val id = store.activePc()?.pcId.orEmpty()
        if (id != cachePcId) {
            cachePcId = id
            invalidateAllSessionCaches()
        }
        return id
    }

    fun invalidateAllSessionCaches() {
        transferCacheLoaded = false
        cachedSharedFiles = emptyList()
        cachedClips = emptyList()
        todoPageCache.clear()
        inboxPageCache = null
        dailyCache = null
        devlogPageCache = null
        notesPageCache = null
        dashboardCache = null
        sysInfoCache = null
        activeAiSessionCache = null
        aiSessionsListCache = null
        autoTasksCache = null
        browseRootsCache = null
        homeSnapshotCache = null
    }

    fun hasTransferCache(): Boolean {
        ensureCacheForActivePc()
        return transferCacheLoaded
    }

    fun getCachedSharedFiles(): List<SharedFileItem> {
        ensureCacheForActivePc()
        return cachedSharedFiles
    }

    fun getCachedClips(): List<ClipboardEntry> {
        ensureCacheForActivePc()
        return cachedClips
    }

    fun saveTransferCache(files: List<SharedFileItem>, clips: List<ClipboardEntry>) {
        ensureCacheForActivePc()
        cachedSharedFiles = files
        cachedClips = clips
        transferCacheLoaded = true
    }

    fun getCachedTodos(filter: TodoFilter): Pair<PageResult<TodoItem>, Boolean>? {
        ensureCacheForActivePc()
        return todoPageCache[filter]
    }

    fun saveCachedTodos(filter: TodoFilter, page: PageResult<TodoItem>, live: Boolean) {
        ensureCacheForActivePc()
        todoPageCache[filter] = page to live
    }

    fun invalidateTodoCaches() {
        todoPageCache.clear()
    }

    fun getCachedInbox(): Pair<PageResult<InboxItem>, Boolean>? {
        ensureCacheForActivePc()
        return inboxPageCache
    }

    fun saveCachedInbox(page: PageResult<InboxItem>, live: Boolean) {
        ensureCacheForActivePc()
        inboxPageCache = page to live
    }

    fun getCachedDaily(): List<DailyEntry>? {
        ensureCacheForActivePc()
        return dailyCache
    }

    fun saveCachedDaily(entries: List<DailyEntry>) {
        ensureCacheForActivePc()
        dailyCache = entries
    }

    fun getCachedDevlogs(): Pair<PageResult<DevlogEntry>, Int>? {
        ensureCacheForActivePc()
        return devlogPageCache
    }

    fun saveCachedDevlogs(page: PageResult<DevlogEntry>, loadedPage: Int) {
        ensureCacheForActivePc()
        devlogPageCache = page to loadedPage
    }

    fun getCachedSysInfo(): PcSysInfo? {
        ensureCacheForActivePc()
        return sysInfoCache
    }

    fun saveCachedSysInfo(info: PcSysInfo) {
        ensureCacheForActivePc()
        sysInfoCache = info
    }

    fun getCachedNotes(): Pair<NotesPageResult, Int>? {
        ensureCacheForActivePc()
        return notesPageCache
    }

    fun saveCachedNotes(page: NotesPageResult, loadedPage: Int) {
        ensureCacheForActivePc()
        notesPageCache = page to loadedPage
    }

    fun getCachedDashboard(): DashboardSnapshot? {
        ensureCacheForActivePc()
        return dashboardCache
    }

    fun saveCachedDashboard(snap: DashboardSnapshot) {
        ensureCacheForActivePc()
        dashboardCache = snap
    }

    fun getActiveAiSession(): AiChatSession? {
        ensureCacheForActivePc()
        return activeAiSessionCache
    }

    fun setActiveAiSession(session: AiChatSession?) {
        ensureCacheForActivePc()
        activeAiSessionCache = session
    }

    fun getCachedAiSessions(): List<AiChatSession>? {
        ensureCacheForActivePc()
        return aiSessionsListCache
    }

    fun saveCachedAiSessions(list: List<AiChatSession>) {
        ensureCacheForActivePc()
        aiSessionsListCache = list
    }

    fun getCachedAutoTasks(): List<AutoTaskItem>? {
        ensureCacheForActivePc()
        return autoTasksCache
    }

    fun saveCachedAutoTasks(tasks: List<AutoTaskItem>) {
        ensureCacheForActivePc()
        autoTasksCache = tasks
    }

    fun getCachedBrowseRoots(): List<BrowseRoot>? {
        ensureCacheForActivePc()
        return browseRootsCache
    }

    fun saveCachedBrowseRoots(roots: List<BrowseRoot>) {
        ensureCacheForActivePc()
        browseRootsCache = roots
    }

    fun getCachedHomeSnapshot(): HomeSnapshot? {
        ensureCacheForActivePc()
        return homeSnapshotCache
    }

    fun saveCachedHomeSnapshot(snap: HomeSnapshot) {
        ensureCacheForActivePc()
        homeSnapshotCache = snap
    }

    fun invalidateHomeSnapshot() {
        homeSnapshotCache = null
    }

    /** 优先走单次聚合接口 `/mobile/v1/home`（1 次请求替代原先 6 次），旧版电脑 404 时无缝回退。 */
    suspend fun loadHomeSnapshot(): Pair<ConnectionSnapshot, HomeSnapshot> = coroutineScope {
        val pc = store.activePc()
        if (pc != null) {
            when (val composite = api.fetchHome(pc)) {
                is AppResult.Success -> {
                    val (st, snap) = composite.data
                    store.updatePermissions(
                        pcId = pc.pcId,
                        permissions = st.permissions,
                        pcName = st.pcName,
                        wolMac = st.wolMac,
                    )
                    updateConnectionState(st)
                    scheduleOfflineSync()
                    snap.dashboard?.let { saveCachedDashboard(it) }
                    if (snap.countdowns.isNotEmpty()) {
                        saveCachedCountdownsLocal(snap.countdowns)
                    }
                    saveCachedHomeSnapshot(snap)
                    return@coroutineScope st to snap
                }
                is AppResult.Failure -> {
                    if (composite.httpStatus != 404) {
                        // 网络不可达或非 404 错误：回落 refreshStatus（含 UDP 自动发现）+ 本地缓存
                    }
                }
            }
        }

        val status = refreshStatus()
        if (!status.online) {
            // 离线时仍可读取本地 Room 缓存的待办、收件箱、离线收藏笔记与倒数日缓存
            val cachedTodos = fetchTodos(TodoFilter.TODAY, limit = 6, offset = 0).first.items
            val cachedInbox = fetchInbox(limit = 3, offset = 0).first.items
            val favNotes = db.noteCacheDao().getFavorites().take(3).map { e ->
                NoteSummary(
                    uid = e.uid,
                    title = e.title,
                    folder = e.folder,
                    tags = e.tagsCsv.split(",").filter { it.isNotBlank() },
                    pinned = e.pinned,
                    wordCount = e.wordCount,
                    excerpt = e.body.replace(Regex("""[#>*`\[\]]"""), " ").trim().take(120),
                    updatedAt = e.updatedAt,
                    isOfflineFavorite = true,
                )
            }
            val snap = HomeSnapshot(
                todayTodos = cachedTodos.filterNot { it.done }.take(5),
                overdueCount = status.todoOverdue,
                inboxItems = cachedInbox.take(3),
                inboxTotal = cachedInbox.size,
                recentNotes = favNotes,
                dashboard = dashboardCache,
                dailyCount = dailyCache?.size ?: 0,
                countdowns = loadCachedCountdownsLocal().take(3),
            )
            saveCachedHomeSnapshot(snap)
            return@coroutineScope status to snap
        }

        val todosJob = async { fetchTodos(TodoFilter.TODAY, limit = 8, offset = 0).first }
        val inboxJob = async { fetchInbox(limit = 3, offset = 0).first }
        val notesJob = async { fetchNotes(page = 1, pageSize = 4) }
        val dashJob = async { fetchDashboard(notifyAlerts = false) }
        val dailyJob = async { fetchDailyEntries() }

        val todosPage = todosJob.await()
        val inboxPage = inboxJob.await()
        val notesRes = notesJob.await()
        val dashRes = dashJob.await()
        val dailyRes = dailyJob.await()

        val recentNotes = when (notesRes) {
            is AppResult.Success -> notesRes.data.items.take(3)
            is AppResult.Failure -> homeSnapshotCache?.recentNotes.orEmpty()
        }
        val dash = when (dashRes) {
            is AppResult.Success -> dashRes.data
            is AppResult.Failure -> dashboardCache
        }
        val dailyCount = when (dailyRes) {
            is AppResult.Success -> dailyRes.data.size
            is AppResult.Failure -> dailyCache?.size ?: 0
        }
        val activeTodos = todosPage.items.filterNot { it.done }.take(5)
        val snap = HomeSnapshot(
            todayTodos = activeTodos,
            overdueCount = status.todoOverdue,
            inboxItems = inboxPage.items.take(3),
            inboxTotal = inboxPage.total ?: status.inboxPending.coerceAtLeast(inboxPage.items.size),
            recentNotes = recentNotes,
            dashboard = dash,
            dailyCount = dailyCount,
            countdowns = loadCachedCountdownsLocal().take(3),
        )
        saveCachedHomeSnapshot(snap)
        status to snap
    }

    val offlineOps: Flow<List<OfflineOpEntity>> = db.offlineOpDao().observeAll()
    val offlineCount: Flow<Int> = db.offlineOpDao().observeCount()

    suspend fun discoverPcs(): List<DiscoveredPc> = LanDiscovery.discover(context)

    suspend fun pairAndSave(
        host: String,
        port: Int,
        code: String,
        deviceName: String,
        deviceModel: String,
    ): AppResult<PairedPc> {
        val res = api.pair(host, port, code, deviceName, deviceModel)
        if (res is AppResult.Success) {
            store.upsertPc(res.data, makeActive = true)
            refreshStatus()
        }
        return res
    }

    suspend fun refreshStatus(autoRediscover: Boolean = true): ConnectionSnapshot {
        val pc = store.activePc() ?: run {
            val empty = ConnectionSnapshot(online = false, errorMessage = "尚未配对电脑")
            _connection.value = empty
            return empty
        }
        when (val res = api.fetchStatus(pc)) {
            is AppResult.Success -> {
                store.updatePermissions(
                    pcId = pc.pcId,
                    permissions = res.data.permissions,
                    pcName = res.data.pcName,
                    wolMac = res.data.wolMac,
                )
                updateConnectionState(res.data)
                scheduleOfflineSync()
                return res.data
            }
            is AppResult.Failure -> {
                // 路由器 DHCP 更换电脑 IP 时，自动走一次 UDP 发现刷新主地址再重试
                if (res.isNetworkError && autoRediscover) {
                    val discovered = LanDiscovery.discover(context, timeoutMs = 1200)
                    val matched = discovered.firstOrNull { it.pcId == pc.pcId }
                    if (matched != null && (matched.ip != pc.lanHost || matched.port != pc.lanPort)) {
                        store.updateLanEndpoint(pc.pcId, matched.ip, matched.port)
                        return refreshStatus(autoRediscover = false)
                    }
                }
                val offline = ConnectionSnapshot(
                    online = false,
                    pcName = pc.pcName,
                    permissions = pc.permissions,
                    errorCode = res.code,
                    errorMessage = res.message,
                )
                _connection.value = offline
                return offline
            }
        }
    }

    suspend fun fetchSharedFiles(): AppResult<List<SharedFileItem>> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchSharedFiles(pc)
    }

    suspend fun fetchClipboard(): AppResult<List<ClipboardEntry>> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchClipboard(pc)
    }

    suspend fun pushClipboard(text: String, queueIfOffline: Boolean = true): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.pushClipboard(pc, text)
        if (res is AppResult.Success) {
            homeSnapshotCache = null
            bumpDataRevision()
            return res
        }
        if (res is AppResult.Failure && res.isNetworkError && queueIfOffline) {
            val cid = UUID.randomUUID().toString()
            val payload = buildJsonObject { put("text", text) }.toString()
            enqueueOffline(pc.pcId, cid, "clipboard", text.take(40), payload)
            return AppResult.Success("电脑离线，已暂存，连网后自动发到电脑剪贴板")
        }
        return res
    }

    suspend fun openUrl(url: String): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        return api.openUrlOnPc(pc, url)
    }

    suspend fun runOcr(imageBase64: String, translate: Boolean, target: String): AppResult<OcrResult> {
        val pc = store.activePc() ?: return noPcError()
        return api.runOcr(pc, imageBase64, translate, target)
    }

    // ---------- 待办（支持离线读缓存 + 离线写队列） ----------

    suspend fun fetchTodos(
        filter: TodoFilter,
        query: String = "",
        limit: Int = 20,
        offset: Int = 0,
    ): Pair<PageResult<TodoItem>, Boolean> {
        val pc = store.activePc()
        if (pc != null) {
            when (val res = api.fetchTodos(pc, filter, query, limit = limit, offset = offset)) {
                is AppResult.Success -> {
                    if (query.isBlank()) {
                        if (offset == 0) {
                            db.cacheDao().clearTodos(filter.apiValue)
                            if (filter == TodoFilter.TODAY) {
                                val cnt = res.data.total ?: res.data.items.count { !it.done }
                                updateConnectionState(_connection.value.copy(todoToday = cnt))
                            }
                        }
                        db.cacheDao().upsertTodos(
                            res.data.items.map {
                                CachedTodoEntity(
                                    id = it.id,
                                    title = it.title,
                                    notes = it.notes,
                                    done = it.done,
                                    priority = it.priority,
                                    tagsCsv = it.tags.joinToString(","),
                                    dueAt = it.dueAt,
                                    pinned = it.pinned,
                                    filterTag = filter.apiValue,
                                )
                            }
                        )
                    }
                    return res.data to true
                }
                is AppResult.Failure -> {
                    if (offset > 0) {
                        return PageResult(emptyList<TodoItem>(), hasMore = true) to false
                    }
                }
            }
        }
        val cached = if (offset == 0) {
            db.cacheDao().getTodos(filter.apiValue).map {
                TodoItem(
                    id = it.id,
                    title = it.title,
                    notes = it.notes,
                    done = it.done,
                    priority = it.priority,
                    tags = it.tagsCsv.split(",").filter { t -> t.isNotBlank() },
                    dueAt = it.dueAt,
                    pinned = it.pinned,
                )
            }
        } else {
            emptyList()
        }
        return PageResult(cached, hasMore = false, total = cached.size) to false
    }

    suspend fun createTodo(
        title: String,
        notes: String = "",
        priority: Int? = null,
        tags: List<String> = emptyList(),
        dueAt: Long? = null,
    ): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        val cid = UUID.randomUUID().toString()
        val res = api.createTodo(pc, title, notes, priority, tags, dueAt, clientId = cid)
        if (res is AppResult.Success) {
            todoPageCache.clear()
            homeSnapshotCache = null
            bumpDataRevision()
            TodoWidgetProvider.requestRefresh(context)
            return AppResult.Success("已添加待办")
        }
        if (res is AppResult.Failure && res.isNetworkError) {
            val payload = buildJsonObject {
                put("title", title)
                if (notes.isNotBlank()) put("notes", notes)
                if (priority != null) put("priority", priority)
                if (tags.isNotEmpty()) put("tags", tags.joinToString(","))
                if (dueAt != null) put("due_at", dueAt)
                put("client_id", cid)
            }.toString()
            enqueueOffline(pc.pcId, cid, "todo", title.take(50), payload)
            return AppResult.Success("已离线暂存待办，连回电脑后自动同步")
        }
        return res as AppResult.Failure
    }

    suspend fun toggleTodo(todoId: Long): AppResult<TodoItem> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.toggleTodo(pc, todoId)
        if (res is AppResult.Success) {
            todoPageCache.clear()
            homeSnapshotCache = null
            bumpDataRevision()
            TodoWidgetProvider.requestRefresh(context)
        }
        return res
    }

    // ---------- 收件箱 / 日报 / 开发日志 ----------

    suspend fun fetchInbox(
        query: String = "",
        limit: Int = 20,
        offset: Int = 0,
    ): Pair<PageResult<InboxItem>, Boolean> {
        val pc = store.activePc()
        if (pc != null) {
            when (val res = api.fetchInbox(pc, "pending", query, limit = limit, offset = offset)) {
                is AppResult.Success -> {
                    if (query.isBlank()) {
                        if (offset == 0) {
                            db.cacheDao().clearInbox()
                            val cnt = res.data.total ?: res.data.items.size
                            updateConnectionState(_connection.value.copy(inboxPending = cnt))
                        }
                        db.cacheDao().upsertInbox(
                            res.data.items.map {
                                CachedInboxEntity(it.id, it.title, it.body, it.source, it.state, it.createdAt)
                            }
                        )
                    }
                    return res.data to true
                }
                is AppResult.Failure -> {
                    if (offset > 0) {
                        return PageResult(emptyList<InboxItem>(), hasMore = true) to false
                    }
                }
            }
        }
        val cached = if (offset == 0) {
            db.cacheDao().getInbox().map {
                InboxItem(it.id, it.title, it.body, it.source, it.state, it.createdAt)
            }
        } else {
            emptyList()
        }
        return PageResult(cached, hasMore = false, total = cached.size) to false
    }

    suspend fun createInbox(title: String, text: String): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        val cid = UUID.randomUUID().toString()
        val res = api.createInbox(pc, title, text, clientId = cid)
        if (res is AppResult.Success) {
            inboxPageCache = null
            homeSnapshotCache = null
            bumpDataRevision()
            return AppResult.Success("已存入电脑收件箱")
        }
        if (res is AppResult.Failure && res.isNetworkError) {
            val payload = buildJsonObject {
                put("title", title)
                put("text", text)
                put("source", "mshare")
                put("client_id", cid)
            }.toString()
            enqueueOffline(pc.pcId, cid, "inbox", (title.ifBlank { text }).take(50), payload)
            return AppResult.Success("已离线暂存收件箱，连回电脑后自动同步")
        }
        return res as AppResult.Failure
    }

    suspend fun inboxAction(itemId: String, action: String): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.inboxAction(pc, itemId, action)
        if (res is AppResult.Success) {
            inboxPageCache = null
            if (action == "todo") todoPageCache.clear()
            homeSnapshotCache = null
            val nextPending = (_connection.value.inboxPending - 1).coerceAtLeast(0)
            updateConnectionState(_connection.value.copy(inboxPending = nextPending))
            bumpDataRevision()
        }
        return res
    }

    suspend fun fetchDailyEntries(day: String = ""): AppResult<List<DailyEntry>> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchDailyEntries(pc, day)
        if (res is AppResult.Success && day.isBlank()) {
            saveCachedDaily(res.data)
        }
        return res
    }

    suspend fun createDaily(content: String, title: String = ""): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        val cid = UUID.randomUUID().toString()
        val res = api.createDaily(pc, content, title, clientId = cid)
        if (res is AppResult.Success) {
            dailyCache = null
            homeSnapshotCache = null
            bumpDataRevision()
            return res
        }
        if (res is AppResult.Failure && res.isNetworkError) {
            val payload = buildJsonObject {
                put("content", content)
                if (title.isNotBlank()) put("title", title)
                put("client_id", cid)
            }.toString()
            enqueueOffline(pc.pcId, cid, "daily", content.take(50), payload)
            return AppResult.Success("已离线暂存日报，连回电脑后自动同步")
        }
        return res
    }

    suspend fun fetchDevlogs(
        query: String = "",
        page: Int = 1,
        pageSize: Int = 15,
    ): AppResult<PageResult<DevlogEntry>> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchDevlogs(pc, query, page = page, pageSize = pageSize)
    }

    suspend fun fetchDevlogDetail(day: String): AppResult<DevlogEntry> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchDevlogDetail(pc, day)
    }

    suspend fun clearOfflineQueue() {
        db.offlineOpDao().clearAll()
    }

    suspend fun executeRemote(action: RemoteAction, minutes: Int? = null): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        return api.executeRemote(pc, action, minutes = minutes)
    }

    suspend fun fetchSysInfo(): AppResult<PcSysInfo> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchSysInfo(pc)
        if (res is AppResult.Success) {
            if (res.data.wolMac.isNotBlank()) {
                store.updateWolMac(pc.pcId, res.data.wolMac)
            }
            saveCachedSysInfo(res.data)
        }
        return res
    }

    suspend fun sendWakeOnLan(targetPc: PairedPc? = null): AppResult<String> {
        val pc = targetPc ?: store.activePc() ?: return noPcError()
        val mac = WolSender.normalizeMac(pc.wolMac)
        if (mac.isEmpty()) {
            return AppResult.Failure(
                code = "NO_WOL_MAC",
                message = "尚未获取「${pc.pcName}」的有线网卡 MAC，请重启电脑端后刷新或前往主机设置手动填写",
            )
        }
        val sent = WolSender.send(mac = mac, lanHostHint = pc.lanHost)
        return sent.fold(
            onSuccess = {
                AppResult.Success("已向「${pc.pcName}」($mac) 发送局域网唤醒包")
            },
            onFailure = { err ->
                AppResult.Failure("WOL_FAILED", err.message ?: "发送远程开机包失败")
            },
        )
    }

    suspend fun fetchScreenPreview(maxWidth: Int = 960): AppResult<ScreenPreview> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchScreenPreview(pc, maxWidth = maxWidth)
    }

    // ---------- V2：笔记浏览 / 搜索 / 离线收藏 ----------

    fun observeFavoriteNotes(): Flow<List<NoteSummary>> =
        db.noteCacheDao().observeFavorites().map { rows ->
            rows.map { e ->
                NoteSummary(
                    uid = e.uid,
                    title = e.title,
                    folder = e.folder,
                    tags = e.tagsCsv.split(",").filter { it.isNotBlank() },
                    pinned = e.pinned,
                    wordCount = e.wordCount,
                    excerpt = e.body.replace(Regex("""[#>*`\[\]]"""), " ").trim().take(140),
                    updatedAt = e.updatedAt,
                    isOfflineFavorite = true,
                )
            }
        }

    suspend fun fetchNotes(
        query: String = "",
        folder: String = "",
        page: Int = 1,
        pageSize: Int = 20,
    ): AppResult<NotesPageResult> {
        val pc = store.activePc() ?: return noPcError()
        val favUids = db.noteCacheDao().getFavorites().map { it.uid }.toSet()
        return when (val r = api.fetchNotes(pc, query = query, folder = folder, page = page, pageSize = pageSize)) {
            is AppResult.Failure -> r
            is AppResult.Success -> {
                val marked = r.data.copy(
                    items = r.data.items.map { it.copy(isOfflineFavorite = favUids.contains(it.uid)) }
                )
                AppResult.Success(marked)
            }
        }
    }

    suspend fun fetchNoteDetail(uid: String): AppResult<NoteDetail> {
        val pc = store.activePc()
        if (pc != null) {
            when (val r = api.fetchNoteDetail(pc, uid)) {
                is AppResult.Success -> {
                    // 若该笔记已离线收藏，顺手刷新本地离线副本
                    if (db.noteCacheDao().isFavorited(uid)) {
                        saveOfflineNote(r.data)
                    }
                    return r
                }
                is AppResult.Failure -> {
                    val offline = getOfflineNote(uid)
                    if (offline != null) return AppResult.Success(offline)
                    return r
                }
            }
        }
        val offline = getOfflineNote(uid)
        return if (offline != null) AppResult.Success(offline) else noPcError()
    }

    suspend fun getOfflineNote(uid: String): NoteDetail? {
        val e = db.noteCacheDao().getByUid(uid) ?: return null
        return NoteDetail(
            uid = e.uid,
            title = e.title,
            body = e.body,
            folder = e.folder,
            tags = e.tagsCsv.split(",").filter { it.isNotBlank() },
            pinned = e.pinned,
            wordCount = e.wordCount,
            updatedAt = e.updatedAt,
        )
    }

    suspend fun isNoteFavorited(uid: String): Boolean = db.noteCacheDao().isFavorited(uid)

    suspend fun toggleNoteFavorite(note: NoteDetail): Boolean {
        return if (db.noteCacheDao().isFavorited(note.uid)) {
            db.noteCacheDao().deleteByUid(note.uid)
            false
        } else {
            saveOfflineNote(note)
            true
        }
    }

    private suspend fun saveOfflineNote(note: NoteDetail) {
        db.noteCacheDao().upsert(
            CachedNoteEntity(
                uid = note.uid,
                title = note.title,
                body = note.body,
                folder = note.folder,
                tagsCsv = note.tags.joinToString(","),
                pinned = note.pinned,
                wordCount = note.wordCount,
                updatedAt = note.updatedAt,
            )
        )
    }

    // ---------- V2：随身 AI 知识库问答 ----------

    suspend fun askAi(
        question: String,
        history: List<Pair<String, String>>,
        useHistory: Boolean = true,
    ): AppResult<AiAskResponse> {
        val pc = store.activePc() ?: return noPcError()
        return api.askAi(pc, question = question, history = history, useHistory = useHistory, enableTools = true)
    }

    suspend fun pollAiResult(jobId: String): AppResult<AiPollResult> {
        val pc = store.activePc() ?: return noPcError()
        return api.pollAiResult(pc, jobId)
    }

    /**
     * 优先走真 SSE（`/mobile/v1/ai/stream`）逐 token 实时流式接收 AI 输出；
     * 若电脑端未重启（404）或中途网络抖动断流，则无缝回退 `/mobile/v1/ai/result` 轮询完成收尾。
     */
    suspend fun streamAiJob(
        jobId: String,
        onUpdate: suspend (AiPollResult) -> Unit,
    ): AppResult<AiPollResult> {
        val pc = store.activePc() ?: return noPcError()
        var current = AiPollResult(jobId = jobId)
        var finished = false

        suspend fun emitMain(snap: AiPollResult) {
            withContext(Dispatchers.Main.immediate) {
                onUpdate(snap)
            }
        }

        val end = api.streamAiJob(pc, jobId) { ev ->
            val obj = runCatching { sseJson.parseToJsonElement(ev.data).jsonObject }.getOrNull()
                ?: return@streamAiJob
            when (ev.event) {
                "snapshot" -> {
                    current = api.parseAiPollResult(jobId, obj)
                    emitMain(current)
                    if (current.done) finished = true
                }
                "delta" -> {
                    val td = runCatching { obj["text_delta"]?.jsonPrimitive?.content.orEmpty() }.getOrDefault("")
                    val rd = runCatching { obj["reasoning_delta"]?.jsonPrimitive?.content.orEmpty() }.getOrDefault("")
                    current = current.copy(
                        text = current.text + td,
                        reasoning = current.reasoning + rd,
                    )
                    emitMain(current)
                }
                "state" -> {
                    val st = api.parseAiStateUpdate(obj)
                    current = current.copy(
                        activity = st.activity,
                        events = st.events,
                        citations = st.citations,
                        proposals = st.proposals,
                        model = st.model.ifBlank { current.model },
                    )
                    emitMain(current)
                }
                "done" -> {
                    current = api.parseAiPollResult(jobId, obj).copy(done = true)
                    finished = true
                    emitMain(current)
                }
            }
        }

        if (finished || current.done) {
            return AppResult.Success(current)
        }
        if (end is SseStreamEnd.Cancelled) {
            return AppResult.Failure("CANCELLED", "已停止生成")
        }
        if (end is SseStreamEnd.HttpError && end.code != 404) {
            return AppResult.Failure("HTTP_${end.code}", end.message, httpStatus = end.code)
        }

        // 旧版电脑 404 或流意外中断：自动回退轮询接管，确保回答不丢
        var consecutiveErr = 0
        while (currentCoroutineContext().isActive) {
            delay(160L)
            when (val poll = api.pollAiResult(pc, jobId)) {
                is AppResult.Failure -> {
                    consecutiveErr++
                    if (consecutiveErr >= 4 || !poll.isNetworkError) {
                        return poll
                    }
                }
                is AppResult.Success -> {
                    consecutiveErr = 0
                    current = poll.data
                    emitMain(current)
                    if (current.done) {
                        return AppResult.Success(current)
                    }
                }
            }
        }
        return AppResult.Failure("CANCELLED", "已停止生成")
    }

    suspend fun stopAi(jobId: String): AppResult<Boolean> {
        val target = store.activePc() ?: return noPcError()
        return api.stopAi(target, jobId)
    }

    suspend fun executeAiActions(proposals: List<AiProposal>): AppResult<AiExecOutcome> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.executeAiActions(pc, proposals)
        if (res is AppResult.Success && res.data.executed > 0) {
            // 执行写入后失效对应业务缓存，返回笔记/待办/收件箱/日报即可直接看到新写入内容
            val kinds = res.data.results.filter { it.ok }.map { it.kind }.toSet()
            if ("create_note" in kinds) notesPageCache = null
            if ("create_todo" in kinds || "complete_todo" in kinds) {
                todoPageCache.clear()
                TodoWidgetProvider.requestRefresh(context)
            }
            if ("save_inbox" in kinds) inboxPageCache = null
            if ("save_daily_entry" in kinds) dailyCache = null
            homeSnapshotCache = null
            bumpDataRevision()
        }
        return res
    }

    suspend fun fetchAiSessions(): AppResult<List<AiChatSession>> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchAiSessions(pc)
        if (res is AppResult.Success) {
            saveCachedAiSessions(res.data)
        }
        return res
    }

    suspend fun saveAiSession(session: AiChatSession): AppResult<Boolean> {
        setActiveAiSession(session)
        val curList = getCachedAiSessions().orEmpty().filterNot { it.id == session.id }
        saveCachedAiSessions(listOf(session) + curList)
        val pc = store.activePc() ?: return noPcError()
        return api.saveAiSession(pc, session)
    }

    suspend fun deleteAiSession(sessionId: String): AppResult<Boolean> {
        if (getActiveAiSession()?.id == sessionId) {
            setActiveAiSession(null)
        }
        getCachedAiSessions()?.let { list ->
            saveCachedAiSessions(list.filterNot { it.id == sessionId })
        }
        val pc = store.activePc() ?: return noPcError()
        return api.deleteAiSession(pc, sessionId)
    }

    // ---------- V2：电脑状态看板与告警通知 ----------

    suspend fun fetchDashboard(notifyAlerts: Boolean = false): AppResult<DashboardSnapshot> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchDashboard(pc)
        if (res is AppResult.Success) {
            saveCachedDashboard(res.data)
            if (res.data.system.wolMac.isNotBlank() && res.data.system.wolMac != pc.wolMac) {
                store.updateWolMac(pc.pcId, res.data.system.wolMac)
            }
            if (notifyAlerts && store.notifyOnAlerts.value) {
                dispatchAlertIfChanged(res.data)
            }
        }
        return res
    }

    private fun dispatchAlertIfChanged(snap: DashboardSnapshot) {
        val digest = snap.alertDigest
        if (digest.isBlank()) {
            if (store.lastAlertDigest().isNotBlank()) store.saveLastAlertDigest("")
            return
        }
        if (digest == store.lastAlertDigest()) return
        store.saveLastAlertDigest(digest)
        val first = snap.alerts.firstOrNull() ?: return
        val extra = if (snap.alerts.size > 1) "（另有 ${snap.alerts.size - 1} 条告警）" else ""
        TransferService.notifyAlert(
            context = context,
            title = first.title,
            message = "${first.detail}$extra",
        )
    }

    fun scheduleAlertMonitor() {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val req = PeriodicWorkRequestBuilder<AlertMonitorWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            "daymark_alert_monitor",
            ExistingPeriodicWorkPolicy.KEEP,
            req,
        )
    }

    // ---------- M14：语音速记与智能分流 ----------

    suspend fun voiceTriagePreview(
        text: String,
        useAi: Boolean = true,
    ): AppResult<VoiceTriageResult> {
        val pc = store.activePc() ?: return noPcError()
        return api.voiceTriage(pc, text = text, mode = "auto", preview = true, useAi = useAi)
    }

    suspend fun voiceTriageCommit(
        text: String,
        target: String,
        title: String = "",
        content: String = "",
        tags: String = "",
        priority: Int? = null,
        useAi: Boolean = true,
    ): AppResult<VoiceTriageResult> {
        val pc = store.activePc() ?: return noPcError()
        val cid = UUID.randomUUID().toString()
        val res = api.voiceTriage(
            pc = pc,
            text = text,
            mode = if (target.isBlank() || target == "auto") "auto" else target,
            preview = false,
            useAi = useAi,
            target = target,
            title = title,
            content = content,
            tags = tags,
            priority = priority,
            clientId = cid,
        )
        if (res is AppResult.Success) {
            when (res.data.target) {
                "todo" -> {
                    todoPageCache.clear()
                    TodoWidgetProvider.requestRefresh(context)
                }
                "daily" -> dailyCache = null
                "note" -> notesPageCache = null
                else -> inboxPageCache = null
            }
            homeSnapshotCache = null
            bumpDataRevision()
            return res
        }
        if (res is AppResult.Failure && res.isNetworkError) {
            val effTarget = target.ifBlank { "inbox" }
            val effTitle = title.ifBlank { text.take(48) }
            val effBody = content.ifBlank { text }
            when (effTarget) {
                "todo" -> {
                    val payload = buildJsonObject {
                        put("title", effTitle)
                        if (effBody != effTitle) put("notes", effBody)
                        if (priority != null) put("priority", priority)
                        if (tags.isNotBlank()) put("tags", tags)
                        put("client_id", cid)
                    }.toString()
                    enqueueOffline(pc.pcId, cid, "todo", effTitle.take(50), payload)
                }
                "daily" -> {
                    val payload = buildJsonObject {
                        put("content", effBody)
                        if (effTitle.isNotBlank()) put("title", effTitle)
                        put("client_id", cid)
                    }.toString()
                    enqueueOffline(pc.pcId, cid, "daily", effBody.take(50), payload)
                }
                else -> {
                    val payload = buildJsonObject {
                        put("title", effTitle)
                        put("text", effBody)
                        put("source", "mshare")
                        put("client_id", cid)
                    }.toString()
                    enqueueOffline(pc.pcId, cid, "inbox", effTitle.take(50), payload)
                }
            }
            return AppResult.Success(
                VoiceTriageResult(
                    target = effTarget,
                    title = effTitle,
                    content = effBody,
                    message = "电脑离线，已暂存到本地队列，连网后自动同步",
                )
            )
        }
        return res
    }

    // ---------- M18：自动化任务遥控 ----------

    suspend fun fetchAutoTasks(): AppResult<List<AutoTaskItem>> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchAutoTasks(pc)
        if (res is AppResult.Success) {
            saveCachedAutoTasks(res.data)
        }
        return res
    }

    suspend fun triggerAutoTask(taskId: Long): AppResult<String> {
        val pc = store.activePc() ?: return noPcError()
        return api.triggerAutoTask(pc, taskId)
    }

    // ---------- M19：授权目录只读浏览 ----------

    suspend fun fetchBrowseRoots(): AppResult<List<BrowseRoot>> {
        val pc = store.activePc() ?: return noPcError()
        val res = api.fetchBrowseRoots(pc)
        if (res is AppResult.Success) {
            saveCachedBrowseRoots(res.data)
        }
        return res
    }

    suspend fun fetchBrowseList(rootId: String, rel: String = "", query: String = ""): AppResult<BrowseListing> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchBrowseList(pc, rootId = rootId, rel = rel, query = query)
    }

    fun getCachedBrowseImage(rootId: String, rel: String, maxSide: Int = 360): android.graphics.Bitmap? {
        val pc = store.activePc() ?: return null
        return api.getCachedBrowseImage(pc.pcId, rootId, rel, maxSide)
    }

    suspend fun fetchBrowseImage(rootId: String, rel: String, maxSide: Int = 360): android.graphics.Bitmap? {
        val pc = store.activePc() ?: return null
        return api.fetchBrowseImage(pc, rootId = rootId, rel = rel, maxSide = maxSide)
    }

    suspend fun fetchBrowseTextPreview(rootId: String, rel: String): AppResult<BrowseTextPreview> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchBrowseTextPreview(pc, rootId = rootId, rel = rel)
    }

    // ---------- M20：指纹查 2FA 动态码（严禁本地持久化或缓存任何验证码） ----------

    suspend fun fetchTotpItems(): AppResult<TotpListResult> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchTotpItems(pc)
    }

    suspend fun fetchTotpCode(entryId: String): AppResult<TotpCodeResult> {
        val pc = store.activePc() ?: return noPcError()
        return api.fetchTotpCode(pc, entryId)
    }

    // ---------- 离线队列排空 ----------

    suspend fun drainOfflineQueue(): Int {
        val ops = db.offlineOpDao().listAll()
        if (ops.isEmpty()) return 0
        var synced = 0
        for (op in ops) {
            val pc = store.pcs.value.firstOrNull { it.pcId == op.pcId } ?: store.activePc() ?: continue
            val path = when (op.kind) {
                "todo" -> "/mobile/v1/todos"
                "inbox" -> "/mobile/v1/inbox"
                "daily" -> "/mobile/v1/daily"
                "clipboard" -> "/mobile/v1/clipboard"
                else -> {
                    db.offlineOpDao().deleteById(op.clientId)
                    continue
                }
            }
            when (val res = api.replayRawPost(pc, path, op.payloadJson)) {
                is AppResult.Success -> {
                    db.offlineOpDao().deleteById(op.clientId)
                    synced++
                }
                is AppResult.Failure -> {
                    db.offlineOpDao().markFailed(op.clientId, res.message)
                    if (res.isNetworkError) break
                }
            }
        }
        return synced
    }

    suspend fun deleteOfflineOp(clientId: String) {
        db.offlineOpDao().deleteById(clientId)
    }

    fun scheduleOfflineSync() {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val req = OneTimeWorkRequestBuilder<SyncWorker>()
            .setConstraints(constraints)
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
            .build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            "daymark_offline_sync",
            ExistingWorkPolicy.KEEP,
            req,
        )
    }

    private suspend fun enqueueOffline(
        pcId: String,
        clientId: String,
        kind: String,
        summary: String,
        payloadJson: String,
    ) {
        db.offlineOpDao().insert(
            OfflineOpEntity(
                clientId = clientId,
                pcId = pcId,
                kind = kind,
                summary = summary,
                payloadJson = payloadJson,
            )
        )
        scheduleOfflineSync()
    }

    private fun noPcError(): AppResult.Failure =
        AppResult.Failure("NOT_PAIRED", "请先配对一台电脑")
}
