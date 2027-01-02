package com.daymark.companion.ui.auto

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.AutoRunSummary
import com.daymark.companion.domain.model.AutoTaskItem
import com.daymark.companion.ui.components.AutoTasksFullPageSkeleton
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** M18：自动化任务遥控（受控权限 auto，默认关闭；列表 + 一键触发 + 最近运行摘要）。 */
@Composable
fun AutoRemoteScreen(
    repository: CompanionRepository,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    val conn by repository.connection.collectAsState()
    val autoRevision by repository.autoRevision.collectAsState()

    val cached = remember { repository.getCachedAutoTasks() }
    var tasks by remember { mutableStateOf(cached.orEmpty()) }
    var loading by remember { mutableStateOf(false) }
    var loadedOnce by remember { mutableStateOf(cached != null) }
    var permissionDenied by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var triggeringId by remember { mutableStateOf<Long?>(null) }
    var expandedIds by remember { mutableStateOf(setOf<Long>()) }

    fun loadTasks(manual: Boolean = false, silent: Boolean = false) {
        scope.launch {
            if (!silent) loading = true
            errorMsg = null
            val res = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                if (manual) repository.refreshStatus()
                val fetched = repository.fetchAutoTasks()
                minShimmer?.await()
                fetched
            }
            when (res) {
                is AppResult.Success -> {
                    tasks = res.data
                    permissionDenied = false
                    if (manual) onNotify("自动化任务已刷新")
                }
                is AppResult.Failure -> {
                    if (res.httpStatus == 403 || res.code == "PERMISSION_DENIED") {
                        permissionDenied = true
                    } else {
                        errorMsg = res.message
                        if (manual || !silent) onNotify(res.message)
                    }
                }
            }
            loading = false
            loadedOnce = true
        }
    }

    LaunchedEffect(autoRevision) {
        if (!loadedOnce) {
            loadTasks(manual = false)
        } else {
            loadTasks(manual = false, silent = true)
        }
    }

    // 有任务正在执行时，静默每 3 秒更新一次运行结果
    val hasRunning = tasks.any { it.running }
    LaunchedEffect(hasRunning) {
        if (!hasRunning) return@LaunchedEffect
        while (true) {
            delay(3000L)
            when (val r = repository.fetchAutoTasks()) {
                is AppResult.Success -> tasks = r.data
                is AppResult.Failure -> break
            }
            if (tasks.none { it.running }) break
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 顶栏（极简返回 + 标题，无冗余刷新按钮）
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 6.dp, end = 16.dp, top = 8.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack, modifier = Modifier.size(44.dp)) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(22.dp),
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "自动化任务",
                    style = MaterialTheme.typography.titleLarge,
                    color = sem.inkPrimary,
                )
                Text(
                    text = buildString {
                        append(conn.pcName.ifBlank { "电脑" })
                        if (tasks.isNotEmpty()) append(" · 共 ${tasks.size} 项")
                        if (hasRunning) append(" · 运行中")
                    },
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = if (hasRunning) sem.linkBlue else sem.inkSecondary,
                )
            }
        }

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { loadTasks(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = loading && (!loadedOnce || tasks.isEmpty() || loading),
                skeleton = { AutoTasksFullPageSkeleton() },
                content = {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(bottom = 28.dp),
                    ) {
                        if (permissionDenied) {
                            item {
                                Spacer(modifier = Modifier.height(16.dp))
                                PermissionGateCard(
                                    title = "尚未开启自动化遥控权限",
                                    body = "出于安全考虑，远程触发自动化任务默认关闭。请在电脑端打开「手机互传」右侧设备管理，为当前手机开启「允许自动化遥控」，再下拉刷新。",
                                )
                            }
                        } else if (!errorMsg.isNullOrBlank() && tasks.isEmpty()) {
                            item {
                                EmptyStateView(
                                    icon = Icons.Outlined.AutoMode,
                                    title = "暂时无法获取自动化任务",
                                    subtitle = errorMsg.orEmpty(),
                                )
                            }
                        } else if (tasks.isEmpty() && loadedOnce) {
                            item {
                                EmptyStateView(
                                    icon = Icons.Outlined.AutoMode,
                                    title = "暂无自动化任务",
                                    subtitle = "在电脑端「自动化」模块创建任务后，可在此一键远程触发",
                                )
                            }
                        } else if (tasks.isNotEmpty()) {
                            item {
                                MinimalSectionTitle(title = "电脑端任务", count = tasks.size)
                            }
                            item {
                                GroupedListCard {
                                    tasks.forEachIndexed { idx, task ->
                                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                        AutoTaskRow(
                                            task = task,
                                            expanded = task.id in expandedIds,
                                            triggering = triggeringId == task.id,
                                            onToggleExpand = {
                                                expandedIds = if (task.id in expandedIds) {
                                                    expandedIds - task.id
                                                } else {
                                                    expandedIds + task.id
                                                }
                                            },
                                            onTrigger = {
                                                if (triggeringId != null || task.running) return@AutoTaskRow
                                                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                                scope.launch {
                                                    triggeringId = task.id
                                                    when (val r = repository.triggerAutoTask(task.id)) {
                                                        is AppResult.Success -> {
                                                            onNotify(r.data)
                                                            loadTasks(silent = true)
                                                        }
                                                        is AppResult.Failure -> onNotify(r.message)
                                                    }
                                                    triggeringId = null
                                                }
                                            },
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
}

@Composable
private fun AutoTaskRow(
    task: AutoTaskItem,
    expanded: Boolean,
    triggering: Boolean,
    onToggleExpand: () -> Unit,
    onTrigger: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val statusColor = when {
        task.running || triggering -> sem.linkBlue
        task.lastStatus in listOf("ok", "success", "done") -> sem.onlineGreen
        task.lastStatus in listOf("error", "failed") -> sem.offlineRed
        else -> sem.inkTertiary
    }
    val statusLabel = when {
        task.running || triggering -> "运行中"
        task.lastStatus in listOf("ok", "success", "done") -> "上次成功"
        task.lastStatus in listOf("error", "failed") -> "上次失败"
        task.lastRun > 0L -> task.lastStatus.ifBlank { "已执行" }
        else -> "尚未运行"
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onToggleExpand)
            .padding(horizontal = 16.dp, vertical = 14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    StatusDot(color = statusColor)
                    Text(
                        text = task.name,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = sem.inkPrimary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false),
                    )
                    if (!task.enabled) {
                        Surface(
                            shape = CircleShape,
                            color = sem.pillTrack,
                        ) {
                            Text(
                                text = "已停用",
                                style = MaterialTheme.typography.labelSmall,
                                color = sem.inkTertiary,
                                modifier = Modifier.padding(horizontal = 7.dp, vertical = 2.dp),
                            )
                        }
                    }
                }
                if (task.goal.isNotBlank()) {
                    Text(
                        text = task.goal,
                        style = MaterialTheme.typography.bodySmall,
                        color = sem.inkSecondary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                }
                Row(
                    modifier = Modifier.padding(top = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (task.scheduleLabel.isNotBlank()) {
                        Surface(
                            shape = RoundedCornerShape(6.dp),
                            color = sem.iconWell,
                        ) {
                            Text(
                                text = task.scheduleLabel,
                                style = MaterialTheme.typography.labelSmall,
                                color = sem.inkSecondary,
                                modifier = Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
                            )
                        }
                    }
                    Text(
                        text = buildString {
                            append(statusLabel)
                            if (task.lastRun > 0L) {
                                append(" · ")
                                append(Formatters.relativeTime(task.lastRun))
                            }
                        },
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = if (task.lastStatus in listOf("error", "failed")) sem.offlineRed else sem.inkTertiary,
                    )
                    if (task.recentRuns.isNotEmpty()) {
                        Icon(
                            imageVector = if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                            contentDescription = null,
                            tint = sem.inkTertiary,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                }
            }

            Spacer(modifier = Modifier.width(12.dp))

            val busy = task.running || triggering
            Surface(
                onClick = onTrigger,
                enabled = !busy,
                shape = CircleShape,
                color = if (busy) sem.iconWell else sem.inkPrimary,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 13.dp, vertical = 8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    if (busy) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(13.dp),
                            strokeWidth = 1.8.dp,
                            color = sem.linkBlue,
                        )
                        Text(
                            text = "运行中",
                            style = MaterialTheme.typography.labelMedium,
                            color = sem.linkBlue,
                        )
                    } else {
                        Icon(
                            imageVector = Icons.Rounded.PlayArrow,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.background,
                            modifier = Modifier.size(15.dp),
                        )
                        Text(
                            text = "运行",
                            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = MaterialTheme.colorScheme.background,
                        )
                    }
                }
            }
        }

        AnimatedVisibility(
            visible = expanded && task.recentRuns.isNotEmpty(),
            enter = expandVertically() + fadeIn(),
            exit = shrinkVertically() + fadeOut(),
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 10.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(MaterialTheme.colorScheme.background)
                    .padding(horizontal = 12.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = "最近运行记录",
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                    color = sem.inkTertiary,
                )
                task.recentRuns.forEach { run ->
                    AutoRunSummaryLine(run)
                }
            }
        }
    }
}

@Composable
private fun AutoRunSummaryLine(run: AutoRunSummary) {
    val sem = LocalDaymarkSemantics.current
    val (label, color) = when (run.status.lowercase()) {
        "ok", "success", "done" -> "成功" to sem.onlineGreen
        "running" -> "运行中" to sem.linkBlue
        "error", "failed" -> "失败" to sem.offlineRed
        else -> run.status.ifBlank { "未知" } to sem.inkTertiary
    }
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                StatusDot(color = color)
                Text(
                    text = label,
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = color,
                )
                if (run.trigger.isNotBlank()) {
                    Text(
                        text = "· ${run.trigger}",
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.inkTertiary,
                    )
                }
            }
            if (run.startedAt > 0L) {
                Text(
                    text = Formatters.relativeTime(run.startedAt),
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
        val detail = run.error.ifBlank { run.summary }
        if (detail.isNotBlank()) {
            Text(
                text = detail,
                style = MaterialTheme.typography.bodySmall,
                color = if (run.error.isNotBlank()) sem.offlineRed else sem.inkSecondary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
internal fun PermissionGateCard(
    title: String,
    body: String,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp),
        shape = RoundedCornerShape(16.dp),
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 20.dp, vertical = 22.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Box(
                modifier = Modifier
                    .size(46.dp)
                    .clip(RoundedCornerShape(13.dp))
                    .background(sem.iconWell),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = Icons.Outlined.Lock,
                    contentDescription = null,
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(22.dp),
                )
            }
            Spacer(modifier = Modifier.height(2.dp))
            Text(
                text = title,
                style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                color = sem.inkPrimary,
            )
            Text(
                text = body,
                style = MaterialTheme.typography.bodySmall,
                color = sem.inkSecondary,
            )
        }
    }
}
