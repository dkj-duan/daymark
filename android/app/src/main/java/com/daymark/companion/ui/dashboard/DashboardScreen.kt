package com.daymark.companion.ui.dashboard

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.AudioFile
import androidx.compose.material.icons.outlined.Dns
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.Lan
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Memory
import androidx.compose.material.icons.outlined.MonitorHeart
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.Speed
import androidx.compose.material.icons.outlined.Storage
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.outlined.VideoFile
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.DashboardSnapshot
import com.daymark.companion.domain.model.MediaTaskStatusItem
import com.daymark.companion.domain.model.MonitorStatusItem
import com.daymark.companion.ui.components.CircularGaugeRing
import com.daymark.companion.ui.components.DashboardFullPageSkeleton
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DualTrendSparkline
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.LatencyMiniBar
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale

@Composable
fun DashboardScreen(
    repository: CompanionRepository,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current
    val conn by repository.connection.collectAsState()
    val dashboardRevision by repository.dashboardRevision.collectAsState()

    val initDash = remember { repository.getCachedDashboard() }
    var snapshot by remember { mutableStateOf(initDash) }
    var cpuHistory by remember {
        mutableStateOf(listOfNotNull(initDash?.system?.cpuPercent))
    }
    var memHistory by remember {
        mutableStateOf(listOfNotNull(initDash?.system?.memPercent))
    }
    var loading by remember { mutableStateOf(false) }
    var loadGen by remember { mutableIntStateOf(0) }

    fun recordSample(d: DashboardSnapshot) {
        d.system.cpuPercent?.let { v -> cpuHistory = (cpuHistory + v).takeLast(18) }
        d.system.memPercent?.let { v -> memHistory = (memHistory + v).takeLast(18) }
    }

    fun load(manual: Boolean = false, silent: Boolean = false) {
        val gen = ++loadGen
        scope.launch {
            if (!silent) loading = true
            val r = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val fetched = repository.fetchDashboard(notifyAlerts = true)
                minShimmer?.await()
                fetched
            }
            if (gen != loadGen) return@launch
            when (r) {
                is AppResult.Success -> {
                    snapshot = r.data
                    recordSample(r.data)
                    if (manual) onNotify("状态看板已更新")
                }
                is AppResult.Failure -> {
                    if (!silent) onNotify(r.message)
                }
            }
            if (!silent) loading = false
        }
    }

    LaunchedEffect(dashboardRevision) {
        if (snapshot == null) load(manual = false) else load(manual = false, silent = true)
    }

    // 看板页面停留期间每 4 秒静默采样一次最新 CPU/内存与任务进度，驱动实时趋势折线图
    LaunchedEffect(conn.online) {
        if (!conn.online) return@LaunchedEffect
        while (true) {
            delay(4000L)
            val r = repository.fetchDashboard(notifyAlerts = true)
            if (r is AppResult.Success) {
                snapshot = r.data
                recordSample(r.data)
            } else {
                break
            }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 顶部返回栏
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack, modifier = Modifier.size(44.dp)) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "状态与监控",
                    style = MaterialTheme.typography.titleLarge,
                    color = sem.inkPrimary,
                )
                Text(
                    text = buildString {
                        append(conn.pcName.ifBlank { "电脑主机" })
                        if (snapshot != null && snapshot!!.ts > 0L) {
                            append(" · 更新于 ")
                            append(Formatters.relativeTime(snapshot!!.ts * 1000L))
                        } else if (!conn.online) {
                            append(" · 离线")
                        }
                    },
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                )
            }
        }

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { load(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = loading,
                skeleton = { DashboardFullPageSkeleton() },
                content = {
                    val data = snapshot
                    if (data == null) {
                        EmptyStateView(
                            icon = Icons.Outlined.MonitorHeart,
                            title = "暂未获取到电脑状态",
                            subtitle = "下拉刷新获取电脑 CPU/内存、站点监控与后台媒体任务进度",
                        )
                    } else {
                        DashboardContent(
                            data = data,
                            cpuHistory = cpuHistory,
                            memHistory = memHistory,
                        )
                    }
                },
            )
        }
    }
}

@Composable
private fun DashboardContent(
    data: DashboardSnapshot,
    cpuHistory: List<Int>,
    memHistory: List<Int>,
) {
    val sem = LocalDaymarkSemantics.current
    val sys = data.system
    val mons = data.monitors
    val tasks = data.mediaTasks

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(top = 4.dp, bottom = 28.dp),
    ) {
        // 1. 活跃告警卡（有故障/证书临期/任务失败时置顶提示）
        if (data.alerts.isNotEmpty()) {
            item(key = "dash-alerts") {
                MinimalSectionTitle(title = "当前告警", count = data.alerts.size)
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp),
                    shape = RoundedCornerShape(16.dp),
                    color = sem.offlineRedSoft,
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 15.dp, vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        data.alerts.take(5).forEach { alert ->
                            Row(
                                verticalAlignment = Alignment.Top,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.WarningAmber,
                                    contentDescription = null,
                                    tint = if (alert.level == "error") sem.offlineRed else sem.warnAmber,
                                    modifier = Modifier
                                        .padding(top = 2.dp)
                                        .size(16.dp),
                                )
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = alert.title,
                                        style = MaterialTheme.typography.labelLarge,
                                        color = sem.inkPrimary,
                                    )
                                    if (alert.detail.isNotBlank()) {
                                        Text(
                                            text = alert.detail,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = sem.inkSecondary,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // 2. 电脑资源（三环形仪表盘 + 实时双线趋势图）
        item(key = "dash-system") {
            MinimalSectionTitle(title = "电脑资源")
            GroupedListCard {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(16.dp),
                ) {
                    val cpuFrac = ((sys.cpuPercent ?: 0) / 100f).coerceIn(0f, 1f)
                    val memFrac = ((sys.memPercent ?: 0) / 100f).coerceIn(0f, 1f)
                    val diskUsedFrac = if (sys.diskFreeGb != null && sys.diskTotalGb != null && sys.diskTotalGb > 0) {
                        ((sys.diskTotalGb - sys.diskFreeGb) / sys.diskTotalGb).toFloat().coerceIn(0f, 1f)
                    } else {
                        0f
                    }
                    val diskPct = (diskUsedFrac * 100f).toInt()
                    val memSub = when {
                        sys.memUsedGb != null && sys.memTotalGb != null ->
                            String.format(Locale.US, "%.1f/%.0fG", sys.memUsedGb, sys.memTotalGb)
                        else -> "已用内存"
                    }
                    val diskSub = when {
                        sys.diskFreeGb != null -> String.format(Locale.US, "余 %.0fG", sys.diskFreeGb)
                        else -> "系统盘"
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceEvenly,
                        verticalAlignment = Alignment.Top,
                    ) {
                        CircularGaugeRing(
                            label = "CPU",
                            valueText = sys.cpuPercent?.let { "$it%" } ?: "—",
                            subText = if ((sys.cpuPercent ?: 0) >= 80) "高负载" else "平稳",
                            fraction = cpuFrac,
                            ringColor = if ((sys.cpuPercent ?: 0) >= 85) sem.offlineRed else sem.linkBlue,
                            icon = Icons.Outlined.Speed,
                            modifier = Modifier.weight(1f),
                        )
                        CircularGaugeRing(
                            label = "内存",
                            valueText = sys.memPercent?.let { "$it%" } ?: "—",
                            subText = memSub,
                            fraction = memFrac,
                            ringColor = if ((sys.memPercent ?: 0) >= 88) sem.warnAmber else sem.onlineGreen,
                            icon = Icons.Outlined.Memory,
                            modifier = Modifier.weight(1f),
                        )
                        CircularGaugeRing(
                            label = "系统盘",
                            valueText = if (sys.diskTotalGb != null) "$diskPct%" else "—",
                            subText = diskSub,
                            fraction = diskUsedFrac,
                            ringColor = if (diskUsedFrac >= 0.90f) sem.offlineRed else sem.inkPrimary,
                            icon = Icons.Outlined.Storage,
                            modifier = Modifier.weight(1f),
                        )
                    }

                    if (cpuHistory.isNotEmpty() || memHistory.isNotEmpty()) {
                        HairlineDivider(startIndent = 0.dp, endIndent = 0.dp)
                        DualTrendSparkline(
                            cpuSamples = cpuHistory,
                            memSamples = memHistory,
                        )
                    }

                    if (sys.uptimeSec != null || sys.activeWindow.isNotBlank()) {
                        HairlineDivider(startIndent = 0.dp, endIndent = 0.dp)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = sys.activeWindow.ifBlank { "前台无活动窗口" },
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.inkSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            sys.uptimeSec?.let { up ->
                                Spacer(modifier = Modifier.width(10.dp))
                                Text(
                                    text = "已运行 ${formatUptime(up)}",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                    color = sem.inkTertiary,
                                )
                            }
                        }
                    }
                }
            }
        }

        // 3. 站点监控
        item(key = "dash-monitors") {
            MinimalSectionTitle(title = "站点监控", count = mons.total)
            if (mons.items.isEmpty()) {
                GroupedListCard {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 20.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = "尚未配置站点或域名监控",
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkTertiary,
                        )
                    }
                }
            } else {
                // 紧凑概览条
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    StatusCountPill("在线 ${mons.up}", sem.onlineGreen, sem.onlineGreenSoft)
                    if (mons.down > 0) StatusCountPill("故障 ${mons.down}", sem.offlineRed, sem.offlineRedSoft)
                    if (mons.degraded > 0) StatusCountPill("降级 ${mons.degraded}", sem.warnAmber, sem.warnAmberSoft)
                    if (mons.expiringSoon > 0) StatusCountPill("临期 ${mons.expiringSoon}", sem.warnAmber, sem.warnAmberSoft)
                }
                Spacer(modifier = Modifier.height(6.dp))
                val maxLat = remember(mons.items) {
                    (mons.items.mapNotNull { it.latencyMs }.maxOrNull() ?: 200.0).coerceAtLeast(120.0)
                }
                GroupedListCard {
                    mons.items.forEachIndexed { idx, mon ->
                        if (idx > 0) HairlineDivider(startIndent = 64.dp, endIndent = 16.dp)
                        MonitorRow(mon = mon, maxLatencyMs = maxLat)
                    }
                }
            }
        }

        // 4. 后台媒体任务
        item(key = "dash-media") {
            MinimalSectionTitle(
                title = if (tasks.activeCount > 0) "后台媒体任务（进行中 ${tasks.activeCount}）" else "后台媒体任务",
                count = tasks.items.size,
            )
            if (tasks.items.isEmpty()) {
                GroupedListCard {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp, vertical = 20.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = "暂无近期图片、音视频或 PDF 后台任务",
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkTertiary,
                        )
                    }
                }
            } else {
                GroupedListCard {
                    tasks.items.forEachIndexed { idx, task ->
                        if (idx > 0) HairlineDivider(startIndent = 64.dp, endIndent = 16.dp)
                        MediaTaskRow(task = task)
                    }
                }
            }
        }
    }
}

@Composable
private fun StatusCountPill(label: String, fg: Color, bg: Color) {
    Surface(
        shape = RoundedCornerShape(99.dp),
        color = bg,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(
                fontWeight = FontWeight.SemiBold,
                fontFeatureSettings = "tnum",
            ),
            color = fg,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun MonitorRow(mon: MonitorStatusItem, maxLatencyMs: Double) {
    val sem = LocalDaymarkSemantics.current
    val dotColor = when (mon.state) {
        "up" -> sem.onlineGreen
        "down" -> sem.offlineRed
        "degraded" -> sem.warnAmber
        else -> sem.inkTertiary
    }
    val typeIcon = when (mon.type.lowercase()) {
        "tcp", "port" -> Icons.Outlined.Lan
        "dns", "ping" -> Icons.Outlined.Dns
        else -> Icons.Outlined.Language
    }
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconSquircle(
            icon = typeIcon,
            tint = dotColor,
            containerColor = when (mon.state) {
                "up" -> sem.onlineGreenSoft
                "down" -> sem.offlineRedSoft
                "degraded" -> sem.warnAmberSoft
                else -> sem.iconWell
            },
            size = 34.dp,
            iconSize = 17.dp,
            cornerRadius = 9.dp,
        )
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(
                    text = mon.name,
                    style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f, fill = false),
                )
                if (mon.certDays != null && mon.certDays <= 30) {
                    Surface(
                        shape = RoundedCornerShape(6.dp),
                        color = if (mon.certDays <= 7) sem.offlineRedSoft else sem.warnAmberSoft,
                    ) {
                        Text(
                            text = if (mon.certDays >= 0) "证书 ${mon.certDays}天" else "证书过期",
                            style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                            color = if (mon.certDays <= 7) sem.offlineRed else sem.warnAmber,
                            modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp),
                        )
                    }
                }
            }
            Text(
                text = buildString {
                    append(mon.target)
                    mon.uptime24h?.let { append(String.format(Locale.US, " · 24h %.1f%%", it)) }
                    if (mon.state == "down" && mon.msg.isNotBlank()) {
                        append(" · ")
                        append(mon.msg)
                    }
                },
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                color = if (mon.state == "down") sem.offlineRed else sem.inkTertiary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(modifier = Modifier.width(8.dp))
        val trailing = when (mon.state) {
            "up", "degraded" -> mon.latencyMs?.let { "${it.toInt()}ms" } ?: "在线"
            "down" -> "故障"
            "paused" -> "已暂停"
            else -> "待探测"
        }
        Column(
            horizontalAlignment = Alignment.End,
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Text(
                text = trailing,
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = FontWeight.SemiBold,
                    fontFeatureSettings = "tnum",
                ),
                color = dotColor,
            )
            if ((mon.state == "up" || mon.state == "degraded") && mon.latencyMs != null && mon.latencyMs > 0) {
                LatencyMiniBar(
                    latencyMs = mon.latencyMs,
                    maxLatencyMs = maxLatencyMs,
                    barColor = dotColor,
                )
            }
        }
    }
}

@Composable
private fun MediaTaskRow(task: MediaTaskStatusItem) {
    val sem = LocalDaymarkSemantics.current
    val icon = when (task.kind) {
        "image" -> Icons.Outlined.Image
        "video" -> Icons.Outlined.VideoFile
        "audio" -> Icons.Outlined.AudioFile
        "pdf" -> Icons.Outlined.PictureAsPdf
        else -> Icons.Outlined.TaskAlt
    }
    val kindLabel = when (task.kind) {
        "image" -> "图片处理"
        "video" -> "视频处理"
        "audio" -> "音频处理"
        "pdf" -> "PDF 工具"
        else -> "后台任务"
    }
    val statusColor = when (task.status) {
        "running", "queued" -> sem.linkBlue
        "done" -> sem.onlineGreen
        "error", "interrupted" -> sem.offlineRed
        else -> sem.inkTertiary
    }
    val statusLabel = when (task.status) {
        "running" -> "${task.percent}%"
        "queued" -> "排队中"
        "done" -> "已完成"
        "error" -> "失败"
        "cancelled" -> "已取消"
        "interrupted" -> "已中断"
        else -> task.status
    }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconSquircle(icon = icon, size = 36.dp, iconSize = 18.dp)
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = "$kindLabel · ${task.tool}",
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = statusLabel,
                    style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                    color = statusColor,
                )
            }
            if (task.status == "running" || task.status == "queued") {
                LinearProgressIndicator(
                    progress = { (task.percent / 100f).coerceIn(0f, 1f) },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(4.dp)
                        .clip(RoundedCornerShape(99.dp)),
                    color = sem.linkBlue,
                    trackColor = sem.iconWell,
                    gapSize = 0.dp,
                    drawStopIndicator = {},
                )
            } else if (task.error.isNotBlank()) {
                Text(
                    text = task.error,
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.offlineRed,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            } else if (task.finishedAt > 0L) {
                Text(
                    text = Formatters.relativeTime(task.finishedAt),
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
    }
}

private fun formatUptime(sec: Long): String {
    val hours = sec / 3600
    val mins = (sec % 3600) / 60
    return when {
        hours >= 24 -> "${hours / 24}天 ${hours % 24}小时"
        hours > 0 -> "${hours}小时 ${mins}分"
        else -> "${mins}分钟"
    }
}
