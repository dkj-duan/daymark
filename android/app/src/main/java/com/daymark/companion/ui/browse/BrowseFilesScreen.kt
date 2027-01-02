package com.daymark.companion.ui.browse

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.BrowseEntry
import com.daymark.companion.domain.model.BrowseListing
import com.daymark.companion.domain.model.BrowseRoot
import com.daymark.companion.ui.auto.PermissionGateCard
import com.daymark.companion.ui.components.BrowseFilesFullPageSkeleton
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.worker.TransferCoordinator
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** M19：电脑端授权白名单目录只读浏览 + 一键高速拉取单文件。 */
@Composable
fun BrowseFilesScreen(
    repository: CompanionRepository,
    transfers: TransferCoordinator,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    val conn by repository.connection.collectAsState()

    val cachedRoots = remember { repository.getCachedBrowseRoots() }
    var roots by remember { mutableStateOf(cachedRoots.orEmpty()) }
    var activeRootId by remember { mutableStateOf(cachedRoots?.firstOrNull()?.id.orEmpty()) }
    var currentRel by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var listing by remember { mutableStateOf<BrowseListing?>(null) }
    var loading by remember { mutableStateOf(false) }
    var loadedOnce by remember { mutableStateOf(false) }
    var permissionDenied by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }
    var reqGen by remember { mutableIntStateOf(0) }

    fun loadDirectory(
        rootId: String = activeRootId,
        rel: String = currentRel,
        q: String = query,
        manual: Boolean = false,
        refreshRoots: Boolean = false,
    ) {
        val gen = ++reqGen
        scope.launch {
            loading = true
            errorMsg = null
            val outcome = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                if (manual) repository.refreshStatus()

                var targetRoots = roots
                if (refreshRoots || targetRoots.isEmpty()) {
                    when (val rr = repository.fetchBrowseRoots()) {
                        is AppResult.Success -> {
                            targetRoots = rr.data
                            roots = targetRoots
                            permissionDenied = false
                        }
                        is AppResult.Failure -> {
                            minShimmer?.await()
                            return@coroutineScope rr
                        }
                    }
                }
                val effRoot = rootId.takeIf { id -> targetRoots.any { it.id == id } }
                    ?: targetRoots.firstOrNull()?.id.orEmpty()
                activeRootId = effRoot
                if (effRoot.isBlank()) {
                    minShimmer?.await()
                    return@coroutineScope AppResult.Success(null)
                }
                val fetched = repository.fetchBrowseList(effRoot, rel = rel, query = q)
                minShimmer?.await()
                fetched
            }
            if (gen != reqGen) return@launch
            when (outcome) {
                is AppResult.Success -> {
                    listing = outcome.data
                    permissionDenied = false
                    if (manual) onNotify("目录已刷新")
                }
                is AppResult.Failure -> {
                    if (outcome.httpStatus == 403 && outcome.code == "PERMISSION_DENIED") {
                        permissionDenied = true
                    } else {
                        errorMsg = outcome.message
                        onNotify(outcome.message)
                    }
                }
            }
            loading = false
            loadedOnce = true
        }
    }

    LaunchedEffect(Unit) {
        loadDirectory(refreshRoots = cachedRoots == null)
    }

    // 搜索关键词防抖筛选
    LaunchedEffect(query) {
        if (!loadedOnce || activeRootId.isBlank()) return@LaunchedEffect
        delay(240L)
        loadDirectory(rootId = activeRootId, rel = currentRel, q = query)
    }

    // 在子目录里按系统返回键先回上一级目录，再退出页面
    BackHandler(enabled = currentRel.isNotBlank()) {
        val parent = listing?.parentRel.orEmpty()
        currentRel = parent
        query = ""
        loadDirectory(rootId = activeRootId, rel = parent, q = "")
    }

    val activeRootName = roots.firstOrNull { it.id == activeRootId }?.name ?: "授权目录"

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 顶栏
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 6.dp, end = 16.dp, top = 8.dp, bottom = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(
                onClick = {
                    if (currentRel.isNotBlank()) {
                        val parent = listing?.parentRel.orEmpty()
                        currentRel = parent
                        query = ""
                        loadDirectory(rootId = activeRootId, rel = parent, q = "")
                    } else {
                        onBack()
                    }
                },
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(22.dp),
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "授权目录",
                    style = MaterialTheme.typography.titleLarge,
                    color = sem.inkPrimary,
                )
                Text(
                    text = buildString {
                        append(conn.pcName.ifBlank { "电脑" })
                        append(" · 只读浏览")
                        if (listing != null) append(" · ${listing!!.total} 项")
                    },
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                )
            }
        }

        // 固定吸顶控制区（白名单目录切换 + 搜索框 + 面包屑）
        if (!permissionDenied && roots.isNotEmpty()) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp)
                    .padding(bottom = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                if (roots.size > 1) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState()),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        roots.forEach { r ->
                            val selected = r.id == activeRootId
                            Surface(
                                onClick = {
                                    if (!selected) {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        activeRootId = r.id
                                        currentRel = ""
                                        query = ""
                                        loadDirectory(rootId = r.id, rel = "", q = "")
                                    }
                                },
                                shape = CircleShape,
                                color = if (selected) sem.inkPrimary else sem.cardSurface,
                                border = if (selected) null else BorderStroke(0.5.dp, sem.subtleStroke),
                            ) {
                                Text(
                                    text = r.name,
                                    style = MaterialTheme.typography.labelMedium.copy(
                                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                    ),
                                    color = if (selected) MaterialTheme.colorScheme.background else sem.inkSecondary,
                                    modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
                                )
                            }
                        }
                    }
                }

                // 搜索框
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(40.dp),
                    shape = RoundedCornerShape(12.dp),
                    color = sem.cardSurface,
                    border = BorderStroke(0.5.dp, sem.subtleStroke),
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxSize()
                            .padding(horizontal = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Search,
                            contentDescription = null,
                            tint = sem.inkTertiary,
                            modifier = Modifier.size(17.dp),
                        )
                        Spacer(modifier = Modifier.width(8.dp))
                        Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
                            if (query.isEmpty()) {
                                Text(
                                    text = "筛选「$activeRootName」中的文件名…",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = sem.inkTertiary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                            BasicTextField(
                                value = query,
                                onValueChange = { query = it },
                                singleLine = true,
                                textStyle = MaterialTheme.typography.bodySmall.copy(color = sem.inkPrimary),
                                cursorBrush = SolidColor(sem.inkPrimary),
                                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                keyboardActions = KeyboardActions(onSearch = {
                                    loadDirectory(rootId = activeRootId, rel = currentRel, q = query)
                                }),
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                        if (query.isNotEmpty()) {
                            Icon(
                                imageVector = Icons.Rounded.Close,
                                contentDescription = "清空",
                                tint = sem.inkTertiary,
                                modifier = Modifier
                                    .size(18.dp)
                                    .clickable { query = "" },
                            )
                        }
                    }
                }

                // 面包屑路径条
                if (currentRel.isNotBlank()) {
                    val segments = currentRel.split("/").filter { it.isNotBlank() }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState()),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        BreadcrumbChip(
                            label = activeRootName,
                            current = false,
                            onClick = {
                                currentRel = ""
                                query = ""
                                loadDirectory(rootId = activeRootId, rel = "", q = "")
                            },
                        )
                        segments.forEachIndexed { idx, seg ->
                            val isLast = idx == segments.lastIndex
                            Text(
                                text = "›",
                                style = MaterialTheme.typography.labelMedium,
                                color = sem.inkTertiary,
                            )
                            val targetRel = segments.take(idx + 1).joinToString("/")
                            BreadcrumbChip(
                                label = seg,
                                current = isLast,
                                onClick = {
                                    if (!isLast) {
                                        currentRel = targetRel
                                        query = ""
                                        loadDirectory(rootId = activeRootId, rel = targetRel, q = "")
                                    }
                                },
                            )
                        }
                    }
                }
            }
        }

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { loadDirectory(manual = true, refreshRoots = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = loading,
                skeleton = { BrowseFilesFullPageSkeleton() },
                content = {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(bottom = 28.dp),
                    ) {
                        if (permissionDenied) {
                            item {
                                Spacer(modifier = Modifier.height(16.dp))
                                PermissionGateCard(
                                    title = "尚未开启授权目录只读浏览",
                                    body = "请在电脑端「手机互传」右侧设备管理为当前手机开启「允许目录只读浏览」，并在下方白名单中添加允许查看的文件夹（如桌面、下载、文档）。",
                                )
                            }
                        } else if (loadedOnce && roots.isEmpty() && errorMsg == null) {
                            item {
                                EmptyStateView(
                                    icon = Icons.Outlined.FolderOpen,
                                    title = "尚未配置授权目录",
                                    subtitle = "请到电脑端「手机互传 → 只读浏览白名单目录」添加文件夹（系统盘与敏感目录默认隔离）",
                                )
                            }
                        } else if (!errorMsg.isNullOrBlank() && listing == null) {
                            item {
                                EmptyStateView(
                                    icon = Icons.Outlined.FolderOpen,
                                    title = "目录读取失败",
                                    subtitle = errorMsg.orEmpty(),
                                )
                            }
                        } else {
                            val items = listing?.items.orEmpty()
                            if (items.isEmpty() && loadedOnce) {
                                item {
                                    EmptyStateView(
                                        icon = Icons.Outlined.Folder,
                                        title = if (query.isNotBlank()) "未找到匹配文件" else "当前目录为空",
                                        subtitle = if (query.isNotBlank()) "试试更换或清空筛选关键词" else "该文件夹下暂无可浏览的常规文件",
                                    )
                                }
                            } else if (items.isNotEmpty()) {
                                item {
                                    MinimalSectionTitle(
                                        title = if (currentRel.isBlank()) activeRootName else currentRel.substringAfterLast('/'),
                                        count = listing?.total,
                                    )
                                }
                                item {
                                    GroupedListCard {
                                        items.forEachIndexed { idx, entry ->
                                            if (idx > 0) HairlineDivider(startIndent = 66.dp, endIndent = 16.dp)
                                            BrowseEntryRow(
                                                entry = entry,
                                                onOpenDir = {
                                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                                    currentRel = entry.rel
                                                    query = ""
                                                    loadDirectory(rootId = activeRootId, rel = entry.rel, q = "")
                                                },
                                                onDownload = {
                                                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                                    transfers.enqueueBrowseDownload(
                                                        rootId = activeRootId,
                                                        rel = entry.rel,
                                                        name = entry.name,
                                                        size = entry.size,
                                                    )
                                                    onNotify("开始下载「${entry.name}」到下载/Daymark")
                                                },
                                            )
                                        }
                                    }
                                }
                                if (listing?.truncated == true) {
                                    item {
                                        Text(
                                            text = "目录条目较多，仅展示前 ${items.size} 项；可使用上方搜索框精准过滤",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = sem.inkTertiary,
                                            modifier = Modifier.padding(horizontal = 22.dp, vertical = 12.dp),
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
private fun BreadcrumbChip(
    label: String,
    current: Boolean,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        onClick = onClick,
        enabled = !current,
        shape = RoundedCornerShape(7.dp),
        color = if (current) sem.iconWell else sem.cardSurface,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(
                fontWeight = if (current) FontWeight.SemiBold else FontWeight.Normal,
            ),
            color = if (current) sem.inkPrimary else sem.linkBlue,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
        )
    }
}

@Composable
private fun BrowseEntryRow(
    entry: BrowseEntry,
    onOpenDir: () -> Unit,
    onDownload: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable { if (entry.isDir) onOpenDir() else onDownload() }
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (entry.isDir) {
            IconSquircle(
                icon = Icons.Outlined.Folder,
                tint = sem.inkPrimary,
                containerColor = sem.iconWell,
                size = 38.dp,
                iconSize = 20.dp,
            )
        } else {
            Box(
                modifier = Modifier
                    .size(38.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(sem.iconWell),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = entry.ext.ifBlank { Formatters.fileExtLabel(entry.name) }.take(4),
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontFamily = FontFamily.Monospace,
                        fontWeight = FontWeight.SemiBold,
                        fontSize = 10.sp,
                    ),
                    color = sem.inkSecondary,
                    maxLines = 1,
                )
            }
        }
        Spacer(modifier = Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = entry.name,
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = buildString {
                    if (entry.isDir) {
                        append("文件夹")
                    } else {
                        append(Formatters.size(entry.size))
                    }
                    if (entry.mtimeMs > 0L) {
                        append(" · ")
                        append(Formatters.relativeTime(entry.mtimeMs))
                    }
                },
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                color = sem.inkTertiary,
                maxLines = 1,
                modifier = Modifier.padding(top = 2.dp),
            )
        }
        Spacer(modifier = Modifier.width(10.dp))
        if (entry.isDir) {
            Icon(
                imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                contentDescription = "进入文件夹",
                tint = sem.inkTertiary,
                modifier = Modifier.size(20.dp),
            )
        } else {
            Surface(
                onClick = onDownload,
                shape = CircleShape,
                color = sem.iconWell,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Download,
                        contentDescription = "下载",
                        tint = sem.inkPrimary,
                        modifier = Modifier.size(14.dp),
                    )
                    Text(
                        text = "下载",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                        color = sem.inkPrimary,
                    )
                }
            }
        }
    }
}
