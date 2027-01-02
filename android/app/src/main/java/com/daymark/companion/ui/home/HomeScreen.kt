package com.daymark.companion.ui.home

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.Article
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.Cake
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.DocumentScanner
import androidx.compose.material.icons.outlined.Event
import androidx.compose.material.icons.outlined.Key
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.MonitorHeart
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.PowerSettingsNew
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.UploadFile
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.animation.core.animateFloatAsState
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.CountdownItem
import com.daymark.companion.domain.model.DashboardSnapshot
import com.daymark.companion.domain.model.HomeSnapshot
import com.daymark.companion.domain.model.InboxItem
import com.daymark.companion.domain.model.NoteSummary
import com.daymark.companion.domain.model.TodoItem
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.HomeFullPageSkeleton
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.MiniRingMetric
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.components.WeeklyActivityBarChart
import com.daymark.companion.ui.records.VoiceCaptureSheet
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.ui.theme.LocalReducedMotion
import com.daymark.companion.worker.TransferCoordinator
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.Calendar

/**
 * 手机端默认首页（Operate 模式）：
 * - 聚焦「此刻最需要看与做的事」：问候与电脑在线状态胶囊、AI 知识库 + 语音速记入口、4 项高频直达操作、
 *   可 1 键勾选的今日待办、电脑资源/站点监控/告警实况、待整理收件与最近笔记（点击直入全文阅读）。
 * - 严格遵守极简克制规范：零顶栏刷新按钮、弹性下拉刷新 + 全页 1:1 同步扫光骨架屏 + 会话级缓存切页秒开不重刷。
 */
@Composable
fun HomeScreen(
    repository: CompanionRepository,
    transfers: TransferCoordinator,
    onOpenAi: () -> Unit,
    onOpenDashboard: () -> Unit,
    onOpenRemote: () -> Unit,
    onOpenTotp: () -> Unit,
    onOpenTransfer: () -> Unit,
    onTriggerOcr: () -> Unit,
    onOpenTodos: () -> Unit,
    onOpenRecordsTab: (subTab: Int) -> Unit,
    onOpenNote: (NoteSummary) -> Unit,
    onWakeOnLan: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()

    val conn by repository.connection.collectAsState()
    val pcs by repository.store.pcs.collectAsState()
    val activePcId by repository.store.activePcId.collectAsState()
    val homeRevision by repository.homeRevision.collectAsState()
    val sseConnected by repository.sseConnected.collectAsState()
    val offlineCount by repository.offlineCount.collectAsState(initial = 0)
    val activePc = pcs.firstOrNull { it.pcId == activePcId } ?: pcs.firstOrNull()

    val cachedInit = remember { repository.getCachedHomeSnapshot() }
    var snapshot by remember { mutableStateOf(cachedInit ?: HomeSnapshot()) }
    var loadedOnce by remember { mutableStateOf(cachedInit != null) }
    var refreshing by remember { mutableStateOf(false) }
    var showVoiceCapture by remember { mutableStateOf(false) }
    var completingIds by remember { mutableStateOf(setOf<Long>()) }

    val filePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments()
    ) { uris ->
        if (uris.isNotEmpty()) {
            transfers.enqueueUploads(uris, nextAction = "inbox", source = "home")
            onNotify("已加入上传队列：${uris.size} 个文件")
            onOpenTransfer()
        }
    }

    fun loadHome(manual: Boolean = false, silent: Boolean = false) {
        scope.launch {
            if (!silent) refreshing = true
            val (st, snap) = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val result = repository.loadHomeSnapshot()
                minShimmer?.await()
                result
            }
            snapshot = snap
            loadedOnce = true
            if (!silent) refreshing = false
            if (manual) {
                onNotify(if (st.online) "首页已刷新" else "电脑当前离线，已显示本地缓存")
            }
        }
    }

    LaunchedEffect(activePcId, homeRevision) {
        val cached = repository.getCachedHomeSnapshot()
        if (cached != null) {
            snapshot = cached
            loadedOnce = true
            // 0ms 先出缓存，随即在后台静默同步最新数据（不闪骨架屏）
            loadHome(manual = false, silent = true)
        } else {
            loadHome(manual = false, silent = false)
        }
    }

    // SSE 已连通时完全由电脑端毫秒级推送驱动，零轮询；仅在 SSE 未连通（如旧版电脑未重启）时走低频兜底
    LaunchedEffect(activePcId, sseConnected) {
        if (sseConnected) return@LaunchedEffect
        while (isActive) {
            delay(12_000L)
            if (!refreshing) {
                loadHome(manual = false, silent = true)
            }
        }
    }

    fun toggleTodoOptimistic(item: TodoItem) {
        if (item.id in completingIds) return
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        completingIds = completingIds + item.id
        scope.launch {
            when (val r = repository.toggleTodo(item.id)) {
                is AppResult.Success -> {
                    repository.invalidateTodoCaches()
                    val updated = snapshot.todayTodos.filterNot { it.id == item.id }
                    val next = snapshot.copy(todayTodos = updated)
                    snapshot = next
                    repository.saveCachedHomeSnapshot(next)
                    onNotify("已完成「${item.title.take(18)}」")
                }
                is AppResult.Failure -> {
                    onNotify(r.message)
                }
            }
            completingIds = completingIds - item.id
        }
    }

    val greeting = remember { timeGreeting() }
    val dateLabel = remember { Formatters.todayHeading() }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding(),
    ) {
        // ---- 极简首页顶栏：左侧问候 + 日期，右侧实时电脑连接胶囊 ----
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 20.dp, end = 16.dp, top = 12.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = greeting,
                    style = MaterialTheme.typography.headlineLarge,
                    color = sem.inkPrimary,
                    maxLines = 1,
                )
                Text(
                    text = buildString {
                        append(dateLabel)
                        if (snapshot.dailyCount > 0) append(" · 已记 ${snapshot.dailyCount} 条日报")
                        if (offlineCount > 0) append(" · $offlineCount 条待补传")
                    },
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp),
                )
            }
            Spacer(modifier = Modifier.width(10.dp))
            HostStatusPill(
                pcName = activePc?.pcName?.ifBlank { conn.pcName } ?: "电脑",
                online = conn.online,
                sseConnected = sseConnected,
                latencyMs = conn.latencyMs,
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    if (conn.online) onOpenDashboard() else onWakeOnLan()
                },
            )
        }

        DaymarkPullRefresh(
            isRefreshing = refreshing,
            onRefresh = { loadHome(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = refreshing || !loadedOnce,
                skeleton = { HomeFullPageSkeleton() },
                content = {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(top = 4.dp, bottom = 24.dp),
                    ) {
                        // ---- 1. AI 知识库 + 语音速记命令条 ----
                        item(key = "home-command-bar") {
                            HomeCommandBar(
                                onOpenAi = onOpenAi,
                                onOpenVoice = {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    showVoiceCapture = true
                                },
                            )
                        }

                        // ---- 2. 高频 4 项直达操作坞 ----
                        item(key = "home-quick-dock") {
                            Spacer(modifier = Modifier.height(12.dp))
                            GroupedListCard {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 6.dp, vertical = 12.dp),
                                    horizontalArrangement = Arrangement.SpaceEvenly,
                                ) {
                                    HomeDockButton(
                                        icon = Icons.Outlined.UploadFile,
                                        label = "发文件",
                                        onClick = { filePicker.launch(arrayOf("*/*")) },
                                        modifier = Modifier.weight(1f),
                                    )
                                    HomeDockButton(
                                        icon = Icons.Outlined.DocumentScanner,
                                        label = "拍图 OCR",
                                        onClick = onTriggerOcr,
                                        modifier = Modifier.weight(1f),
                                    )
                                    HomeDockButton(
                                        icon = Icons.Outlined.PlayCircle,
                                        label = "电脑遥控",
                                        onClick = onOpenRemote,
                                        modifier = Modifier.weight(1f),
                                    )
                                    HomeDockButton(
                                        icon = Icons.Outlined.Key,
                                        label = "2FA 动态码",
                                        onClick = onOpenTotp,
                                        modifier = Modifier.weight(1f),
                                    )
                                }
                            }
                        }

                        // ---- 3. 今日待办（真实 1 键勾选） ----
                        item(key = "home-todo-hdr") {
                            MinimalSectionTitle(
                                title = "今日待办",
                                count = snapshot.todayTodos.size.takeIf { it > 0 },
                                trailing = {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                                    ) {
                                        if (snapshot.overdueCount > 0) {
                                            Surface(
                                                shape = CircleShape,
                                                color = sem.offlineRedSoft,
                                            ) {
                                                Text(
                                                    text = "逾期 ${snapshot.overdueCount}",
                                                    style = MaterialTheme.typography.labelSmall.copy(
                                                        fontWeight = FontWeight.SemiBold,
                                                        fontFeatureSettings = "tnum",
                                                    ),
                                                    color = sem.offlineRed,
                                                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
                                                )
                                            }
                                        }
                                        SectionJumpLink(label = "全部", onClick = onOpenTodos)
                                    }
                                },
                            )
                        }
                        item(key = "home-todo-card") {
                            GroupedListCard {
                                if (snapshot.todayTodos.isEmpty()) {
                                    Row(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable(onClick = onOpenTodos)
                                            .padding(horizontal = 16.dp, vertical = 16.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    ) {
                                        Icon(
                                            imageVector = Icons.Rounded.CheckCircle,
                                            contentDescription = null,
                                            tint = sem.onlineGreen,
                                            modifier = Modifier.size(20.dp),
                                        )
                                        Column(modifier = Modifier.weight(1f)) {
                                            Text(
                                                text = "今日待办已清空",
                                                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                                                color = sem.inkPrimary,
                                            )
                                            Text(
                                                text = "点此查看全部待办，或按上方麦克风语音速记",
                                                style = MaterialTheme.typography.bodySmall,
                                                color = sem.inkSecondary,
                                            )
                                        }
                                    }
                                } else {
                                    val visibleTodos = snapshot.todayTodos.take(4)
                                    visibleTodos.forEachIndexed { idx, todo ->
                                        if (idx > 0) HairlineDivider(startIndent = 48.dp, endIndent = 16.dp)
                                        HomeTodoRow(
                                            item = todo,
                                            completing = todo.id in completingIds,
                                            onToggle = { toggleTodoOptimistic(todo) },
                                            onOpenList = onOpenTodos,
                                        )
                                    }
                                }
                            }
                        }

                        // ---- 4. 电脑与监控实况（单卡紧凑遥测 + 告警条 / 离线远程唤醒） ----
                        item(key = "home-pc-hdr") {
                            MinimalSectionTitle(
                                title = "电脑与监控",
                                trailing = {
                                    SectionJumpLink(
                                        label = if (conn.online) "看板" else "遥控",
                                        onClick = if (conn.online) onOpenDashboard else onOpenRemote,
                                    )
                                },
                            )
                        }
                        item(key = "home-pc-card") {
                            HomePcOverviewCard(
                                pcName = activePc?.pcName?.ifBlank { conn.pcName } ?: "电脑",
                                online = conn.online,
                                hasWolMac = !activePc?.wolMac.isNullOrBlank(),
                                dashboard = snapshot.dashboard,
                                onOpenDashboard = onOpenDashboard,
                                onWakeOnLan = onWakeOnLan,
                            )
                        }

                        // ---- 4.2 本周轨迹 7 日堆叠柱状图（与电脑端同源，0 额外请求） ----
                        if (snapshot.weekSeries.isNotEmpty()) {
                            item(key = "home-week-hdr") {
                                MinimalSectionTitle(
                                    title = "本周轨迹",
                                    trailing = {
                                        SectionJumpLink(
                                            label = "日报",
                                            onClick = { onOpenRecordsTab(1) },
                                        )
                                    },
                                )
                            }
                            item(key = "home-week-chart") {
                                GroupedListCard {
                                    WeeklyActivityBarChart(series = snapshot.weekSeries)
                                }
                            }
                        }

                        // ---- 4.5 近期倒数日 / 纪念日（随 /mobile/v1/home 零额外请求返回） ----
                        if (snapshot.countdowns.isNotEmpty()) {
                            item(key = "home-cd-hdr") {
                                MinimalSectionTitle(title = "倒数日与纪念日")
                            }
                            item(key = "home-cd-card") {
                                GroupedListCard {
                                    snapshot.countdowns.take(3).forEachIndexed { idx, cd ->
                                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                        HomeCountdownRow(item = cd)
                                    }
                                }
                            }
                        }

                        // ---- 5. 待整理收件箱（仅在有待整理项时展示，避免空卡片占位） ----
                        if (snapshot.inboxItems.isNotEmpty()) {
                            item(key = "home-inbox-hdr") {
                                MinimalSectionTitle(
                                    title = "待整理收件",
                                    count = snapshot.inboxTotal.takeIf { it > 0 },
                                    trailing = {
                                        SectionJumpLink(
                                            label = "收件箱",
                                            onClick = { onOpenRecordsTab(0) },
                                        )
                                    },
                                )
                            }
                            item(key = "home-inbox-card") {
                                GroupedListCard {
                                    snapshot.inboxItems.take(3).forEachIndexed { idx, item ->
                                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                        HomeInboxRow(
                                            item = item,
                                            onClick = { onOpenRecordsTab(0) },
                                        )
                                    }
                                }
                            }
                        }

                        // ---- 6. 最近笔记（点击直入 NoteDetailScreen 全文阅读） ----
                        if (snapshot.recentNotes.isNotEmpty()) {
                            item(key = "home-notes-hdr") {
                                MinimalSectionTitle(
                                    title = if (conn.online) "最近笔记" else "离线收藏笔记",
                                    trailing = {
                                        SectionJumpLink(
                                            label = "全部笔记",
                                            onClick = { onOpenRecordsTab(2) },
                                        )
                                    },
                                )
                            }
                            item(key = "home-notes-card") {
                                GroupedListCard {
                                    snapshot.recentNotes.take(3).forEachIndexed { idx, note ->
                                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                        HomeNoteRow(
                                            note = note,
                                            onClick = { onOpenNote(note) },
                                        )
                                    }
                                }
                            }
                        }
                    }
                },
            )
        }
    }

    if (showVoiceCapture) {
        VoiceCaptureSheet(
            repository = repository,
            onDismiss = { showVoiceCapture = false },
            onCommitted = { _, msg ->
                showVoiceCapture = false
                onNotify(msg)
                loadHome(manual = false)
            },
            onNotify = onNotify,
        )
    }
}

@Composable
private fun HostStatusPill(
    pcName: String,
    online: Boolean,
    sseConnected: Boolean = false,
    latencyMs: Int?,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        onClick = onClick,
        shape = CircleShape,
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(5.dp),
        ) {
            StatusDot(
                color = if (online) sem.onlineGreen else sem.offlineRed,
                pulsing = online && sseConnected,
            )
            Text(
                text = buildString {
                    append(pcName.take(10))
                    if (online && sseConnected) {
                        append(" · 实时")
                    } else if (online && latencyMs != null) {
                        append(" · ${latencyMs}ms")
                    } else if (!online) {
                        append(" · 离线")
                    }
                },
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = FontWeight.Medium,
                    fontFeatureSettings = "tnum",
                ),
                color = sem.inkPrimary,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun HomeCommandBar(
    onOpenAi: () -> Unit,
    onOpenVoice: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp),
        shape = RoundedCornerShape(16.dp),
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onOpenAi)
                .padding(start = 12.dp, end = 8.dp, top = 8.dp, bottom = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconSquircle(
                icon = Icons.Outlined.AutoAwesome,
                tint = sem.linkBlue,
                containerColor = sem.linkBlueSoft,
                size = 34.dp,
                iconSize = 18.dp,
                cornerRadius = 10.dp,
            )
            Spacer(modifier = Modifier.width(10.dp))
            Text(
                text = "问 AI 知识库，总结今日进展或查资料…",
                style = MaterialTheme.typography.bodyMedium,
                color = sem.inkSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Spacer(modifier = Modifier.width(8.dp))
            Surface(
                onClick = onOpenVoice,
                shape = CircleShape,
                color = sem.inkPrimary,
                modifier = Modifier.size(36.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Outlined.Mic,
                        contentDescription = "语音速记",
                        tint = MaterialTheme.colorScheme.background,
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun HomeDockButton(
    icon: ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed && !reduced) 0.94f else 1f,
        animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
        label = "homeDockScale",
    )

    Column(
        modifier = modifier
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clip(RoundedCornerShape(12.dp))
            .clickable(interactionSource = interaction, indication = null) {
                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                onClick()
            }
            .padding(vertical = 4.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        IconSquircle(
            icon = icon,
            tint = sem.inkPrimary,
            containerColor = sem.iconWell,
            size = 42.dp,
            iconSize = 20.dp,
            cornerRadius = 12.dp,
        )
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
            color = sem.inkPrimary,
            maxLines = 1,
        )
    }
}

@Composable
private fun SectionJumpLink(
    label: String,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .clip(CircleShape)
            .clickable(onClick = onClick)
            .padding(horizontal = 6.dp, vertical = 3.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = sem.inkSecondary,
        )
        Icon(
            imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
            contentDescription = null,
            tint = sem.inkTertiary,
            modifier = Modifier.size(16.dp),
        )
    }
}

@Composable
private fun HomeTodoRow(
    item: TodoItem,
    completing: Boolean,
    onToggle: () -> Unit,
    onOpenList: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val checkTint by animateColorAsState(
        targetValue = when {
            completing -> sem.onlineGreen
            item.priority >= 2 -> sem.offlineRed
            else -> sem.inkTertiary
        },
        animationSpec = tween(DaymarkMotion.STATE_MS),
        label = "homeTodoCheck",
    )
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onOpenList)
            .padding(start = 8.dp, end = 16.dp, top = 6.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(CircleShape)
                .clickable(onClick = onToggle),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = if (completing) Icons.Outlined.CheckCircle else Icons.Outlined.RadioButtonUnchecked,
                contentDescription = "完成待办",
                tint = checkTint,
                modifier = Modifier.size(20.dp),
            )
        }
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = item.title,
                style = MaterialTheme.typography.bodyLarge.copy(
                    textDecoration = if (completing) TextDecoration.LineThrough else TextDecoration.None,
                ),
                color = if (completing) sem.inkTertiary else sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (item.tags.isNotEmpty() || item.priority >= 2) {
                Row(
                    modifier = Modifier.padding(top = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (item.priority >= 2) {
                        Text(
                            text = "高优先",
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                            color = sem.offlineRed,
                        )
                    }
                    item.tags.take(2).forEach { tag ->
                        Text(
                            text = "#$tag",
                            style = MaterialTheme.typography.labelSmall,
                            color = sem.inkTertiary,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun HomePcOverviewCard(
    pcName: String,
    online: Boolean,
    hasWolMac: Boolean,
    dashboard: DashboardSnapshot?,
    onOpenDashboard: () -> Unit,
    onWakeOnLan: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    GroupedListCard {
        if (!online) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 15.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "$pcName 当前离线",
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = sem.inkPrimary,
                    )
                    Text(
                        text = if (hasWolMac) "支持局域网魔术包一键远程开机" else "请确认电脑已启动日迹并处于同一网络",
                        style = MaterialTheme.typography.bodySmall,
                        color = sem.inkSecondary,
                        modifier = Modifier.padding(top = 2.dp),
                    )
                }
                if (hasWolMac) {
                    Spacer(modifier = Modifier.width(10.dp))
                    Surface(
                        onClick = onWakeOnLan,
                        shape = CircleShape,
                        color = sem.inkPrimary,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Outlined.PowerSettingsNew,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.background,
                                modifier = Modifier.size(14.dp),
                            )
                            Text(
                                text = "远程开机",
                                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                color = MaterialTheme.colorScheme.background,
                            )
                        }
                    }
                }
            }
            return@GroupedListCard
        }

        val alerts = dashboard?.alerts.orEmpty()
        if (alerts.isNotEmpty()) {
            val first = alerts.first()
            val isErr = first.level == "error"
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(if (isErr) sem.offlineRedSoft else sem.warnAmberSoft)
                    .clickable(onClick = onOpenDashboard)
                    .padding(horizontal = 16.dp, vertical = 11.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.WarningAmber,
                    contentDescription = null,
                    tint = if (isErr) sem.offlineRed else sem.warnAmber,
                    modifier = Modifier.size(17.dp),
                )
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = first.title,
                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                        color = if (isErr) sem.offlineRed else sem.warnAmber,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (first.detail.isNotBlank()) {
                        Text(
                            text = first.detail,
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                if (alerts.size > 1) {
                    Text(
                        text = "+${alerts.size - 1}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = if (isErr) sem.offlineRed else sem.warnAmber,
                    )
                }
            }
            HairlineDivider(startIndent = 0.dp, endIndent = 0.dp)
        }

        val sys = dashboard?.system
        val mon = dashboard?.monitors
        val mt = dashboard?.mediaTasks
        val cpuVal = sys?.cpuPercent
        val memVal = sys?.memPercent
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clickable(onClick = onOpenDashboard)
                .padding(horizontal = 16.dp, vertical = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // CPU + 内存迷你圆环指示器
            Row(
                modifier = Modifier.weight(1.25f),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    MiniRingMetric(
                        percent = cpuVal,
                        ringColor = if ((cpuVal ?: 0) >= 85) sem.offlineRed else sem.linkBlue,
                    )
                    Column {
                        Text("CPU", style = MaterialTheme.typography.labelSmall, color = sem.inkTertiary)
                        Text(
                            text = cpuVal?.let { "$it%" } ?: "--",
                            style = MaterialTheme.typography.labelLarge.copy(
                                fontWeight = FontWeight.SemiBold,
                                fontFeatureSettings = "tnum",
                            ),
                            color = sem.inkPrimary,
                        )
                    }
                }
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    MiniRingMetric(
                        percent = memVal,
                        ringColor = if ((memVal ?: 0) >= 88) sem.warnAmber else sem.onlineGreen,
                    )
                    Column {
                        Text("内存", style = MaterialTheme.typography.labelSmall, color = sem.inkTertiary)
                        Text(
                            text = memVal?.let { "$it%" } ?: "--",
                            style = MaterialTheme.typography.labelLarge.copy(
                                fontWeight = FontWeight.SemiBold,
                                fontFeatureSettings = "tnum",
                            ),
                            color = sem.inkPrimary,
                        )
                    }
                }
            }
            TelemetryColumn(
                icon = Icons.Outlined.MonitorHeart,
                label = "站点监控",
                value = when {
                    mon == null || mon.total == 0 -> "未配置"
                    mon.down > 0 -> "${mon.down} 故障"
                    else -> "${mon.up}/${mon.total} 正常"
                },
                valueColor = when {
                    mon == null || mon.total == 0 -> sem.inkSecondary
                    mon.down > 0 -> sem.offlineRed
                    else -> sem.onlineGreen
                },
                modifier = Modifier.weight(0.95f),
            )
            TelemetryColumn(
                icon = Icons.Outlined.Bolt,
                label = "后台任务",
                value = when {
                    mt == null -> "--"
                    mt.activeCount > 0 -> "${mt.activeCount} 运行"
                    else -> "空闲"
                },
                valueColor = if ((mt?.activeCount ?: 0) > 0) sem.linkBlue else sem.inkSecondary,
                modifier = Modifier.weight(0.75f),
            )
        }
    }
}

@Composable
private fun TelemetryColumn(
    icon: ImageVector,
    label: String,
    value: String,
    valueColor: Color,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Column(modifier = modifier, verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = sem.inkTertiary,
                modifier = Modifier.size(12.dp),
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = sem.inkTertiary,
                maxLines = 1,
            )
        }
        Text(
            text = value,
            style = MaterialTheme.typography.labelLarge.copy(
                fontWeight = FontWeight.SemiBold,
                fontFeatureSettings = "tnum",
            ),
            color = valueColor,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun HomeInboxRow(
    item: InboxItem,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val src = remember(item.source) { Formatters.sourceMeta(item.source) }
    val cleanTitle = item.title.ifBlank { Formatters.stripMarkdownSnippet(item.body).take(48) }.ifBlank { "未命名收件" }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconSquircle(
            icon = src.icon,
            tint = sem.inkSecondary,
            containerColor = sem.iconWell,
            size = 34.dp,
            iconSize = 17.dp,
            cornerRadius = 9.dp,
        )
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = cleanTitle,
                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = buildString {
                    append(src.label)
                    if (item.createdAt > 0L) {
                        append(" · ")
                        append(Formatters.relativeTime(item.createdAt))
                    }
                },
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                color = sem.inkTertiary,
                maxLines = 1,
            )
        }
    }
}

@Composable
private fun HomeNoteRow(
    note: NoteSummary,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val snippet = remember(note.excerpt) { Formatters.stripMarkdownSnippet(note.excerpt) }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconSquircle(
            icon = Icons.AutoMirrored.Outlined.Article,
            tint = if (note.isOfflineFavorite) sem.linkBlue else sem.inkSecondary,
            containerColor = if (note.isOfflineFavorite) sem.linkBlueSoft else sem.iconWell,
            size = 34.dp,
            iconSize = 17.dp,
            cornerRadius = 9.dp,
        )
        Spacer(modifier = Modifier.width(12.dp))
        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = note.title.ifBlank { "无标题笔记" },
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (note.isOfflineFavorite) {
                    Spacer(modifier = Modifier.width(6.dp))
                    Icon(
                        imageVector = Icons.Rounded.Bookmark,
                        contentDescription = "已离线收藏",
                        tint = sem.linkBlue,
                        modifier = Modifier.size(14.dp),
                    )
                }
                if (note.updatedAt > 0L) {
                    Spacer(modifier = Modifier.width(8.dp))
                    Text(
                        text = Formatters.relativeTime(note.updatedAt),
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkTertiary,
                    )
                }
            }
            if (snippet.isNotBlank()) {
                Text(
                    text = snippet,
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

private fun timeGreeting(): String {
    val hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY)
    return when (hour) {
        in 5..10 -> "上午好"
        in 11..13 -> "中午好"
        in 14..17 -> "下午好"
        in 18..22 -> "晚上好"
        else -> "夜深了"
    }
}

@Composable
private fun HomeCountdownRow(item: CountdownItem) {
    val sem = LocalDaymarkSemantics.current
    val badge = remember(item) {
        when {
            item.kind == "anniversary" && item.daysSince != null && item.daysSince >= 0 -> "已 ${item.daysSince} 天"
            item.daysUntil == 0 -> "就是今天"
            item.daysUntil != null && item.daysUntil > 0 -> "还有 ${item.daysUntil} 天"
            item.daysLeft == 0 -> "就是今天"
            item.daysLeft != null && item.daysLeft > 0 -> "还有 ${item.daysLeft} 天"
            item.daysLeft != null -> "已过 ${-item.daysLeft} 天"
            else -> item.day.take(10)
        }
    }
    val highlight = item.daysUntil == 0 || item.daysLeft == 0
    val cdIcon = remember(item.title, item.kind) {
        if (item.title.contains("生日") || item.kind == "anniversary") Icons.Outlined.Cake else Icons.Outlined.Event
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconSquircle(
            icon = cdIcon,
            tint = if (highlight) sem.onlineGreen else sem.linkBlue,
            containerColor = if (highlight) sem.onlineGreenSoft else sem.linkBlueSoft,
            size = 34.dp,
            iconSize = 17.dp,
            cornerRadius = 9.dp,
        )
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = item.title,
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            val sub = buildList {
                if (item.nextDay.isNotBlank()) add(item.nextDay) else if (item.day.isNotBlank()) add(item.day)
                if (item.lunarLabel.isNotBlank()) add(item.lunarLabel)
                if (item.note.isNotBlank()) add(item.note)
            }.joinToString(" · ")
            if (sub.isNotBlank()) {
                Text(
                    text = sub,
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkTertiary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp),
                )
            }
        }
        Spacer(modifier = Modifier.width(10.dp))
        Surface(
            shape = CircleShape,
            color = if (highlight) sem.onlineGreenSoft else sem.iconWell,
        ) {
            Text(
                text = badge,
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = FontWeight.SemiBold,
                    fontFeatureSettings = "tnum",
                ),
                color = if (highlight) sem.onlineGreen else sem.inkPrimary,
                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
            )
        }
    }
}
