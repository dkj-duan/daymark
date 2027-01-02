package com.daymark.companion.ui.browse

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.InsertDriveFile
import androidx.compose.material.icons.automirrored.outlined.ViewList
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AudioFile
import androidx.compose.material.icons.outlined.Code
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Download
import androidx.compose.material.icons.outlined.Folder
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.FolderZip
import androidx.compose.material.icons.outlined.GridView
import androidx.compose.material.icons.outlined.Image
import androidx.compose.material.icons.outlined.PictureAsPdf
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.VideoFile
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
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
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.BrowseEntry
import com.daymark.companion.domain.model.BrowseListing
import com.daymark.companion.domain.model.BrowseTextPreview
import com.daymark.companion.domain.model.TransferDirection
import com.daymark.companion.domain.model.TransferStatus
import com.daymark.companion.domain.model.TransferTask
import com.daymark.companion.ui.auto.PermissionGateCard
import com.daymark.companion.ui.components.BrowseFilesFullPageSkeleton
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DaymarkSheetScaffold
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

private val IMAGE_EXTS = setOf("PNG", "JPG", "JPEG", "WEBP", "GIF", "BMP", "TIF", "TIFF", "ICO")
private val TEXT_EXTS = setOf(
    "TXT", "MD", "MARKDOWN", "JSON", "LOG", "CSV", "TSV", "YML", "YAML", "TOML",
    "INI", "CFG", "CONF", "PROPERTIES", "XML", "HTML", "HTM", "CSS", "SCSS",
    "PY", "JS", "JSX", "TS", "TSX", "MJS", "KT", "KTS", "JAVA", "GO", "RS",
    "C", "H", "CPP", "HPP", "CS", "SH", "BASH", "PS1", "BAT", "CMD", "SQL",
)
private val VIDEO_EXTS = setOf("MP4", "MKV", "MOV", "AVI", "WEBM", "FLV", "WMV", "M4V")
private val AUDIO_EXTS = setOf("MP3", "WAV", "FLAC", "M4A", "AAC", "OGG", "OPUS", "WMA")
private val ARCHIVE_EXTS = setOf("ZIP", "RAR", "7Z", "TAR", "GZ", "TGZ", "XZ")

private fun BrowseEntry.effectiveExt(): String =
    ext.ifBlank { Formatters.fileExtLabel(name) }.uppercase()

private fun BrowseEntry.isImageFile(): Boolean = !isDir && effectiveExt() in IMAGE_EXTS
private fun BrowseEntry.isTextFile(): Boolean = !isDir && effectiveExt() in TEXT_EXTS

private data class FileVisualStyle(
    val icon: ImageVector,
    val tint: Color,
    val container: Color,
)

@Composable
private fun fileVisualStyle(ext: String): FileVisualStyle {
    val sem = LocalDaymarkSemantics.current
    return when {
        ext in IMAGE_EXTS -> FileVisualStyle(Icons.Outlined.Image, sem.linkBlue, sem.linkBlueSoft)
        ext == "PDF" -> FileVisualStyle(Icons.Outlined.PictureAsPdf, sem.offlineRed, sem.offlineRedSoft)
        ext in VIDEO_EXTS -> FileVisualStyle(Icons.Outlined.VideoFile, Color(0xFF7C3AED), Color(0xFFF3EEFF))
        ext in AUDIO_EXTS -> FileVisualStyle(Icons.Outlined.AudioFile, sem.linkBlue, sem.linkBlueSoft)
        ext in ARCHIVE_EXTS -> FileVisualStyle(Icons.Outlined.FolderZip, sem.warnAmber, sem.warnAmberSoft)
        ext in TEXT_EXTS -> FileVisualStyle(
            if (ext in setOf("TXT", "MD", "MARKDOWN", "LOG", "CSV")) Icons.Outlined.Description else Icons.Outlined.Code,
            sem.onlineGreen,
            sem.onlineGreenSoft,
        )
        else -> FileVisualStyle(Icons.AutoMirrored.Outlined.InsertDriveFile, sem.inkSecondary, sem.iconWell)
    }
}

/**
 * M19：电脑端授权白名单目录只读浏览（仿 iOS Files / macOS Finder 文件夹视图 + 全格式内联预览）：
 * - 默认 3 列文件夹/缩略图网格视图，右上角可随时切换列表视图；
 * - 图片实时加载 360px 高速缩略图（32MB LRU 缓存），点击全屏灯箱支持双指缩放、双击放大与左右切换全部图片；
 * - 文本/代码/Markdown/JSON/日志点击弹出原生只读预览卡片，支持一键复制与下载原文件；
 * - 其他文件点击弹出详情与下载卡片，支持进度跟踪与系统打开。
 */
@Composable
fun BrowseFilesScreen(
    repository: CompanionRepository,
    transfers: TransferCoordinator,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    val conn by repository.connection.collectAsState()
    val tasks by transfers.tasks.collectAsState()
    var lastNotifiedTaskKey by remember { mutableStateOf("") }

    // 实时感知本页触发的下载结果
    LaunchedEffect(tasks) {
        val recent = tasks.firstOrNull { it.direction == TransferDirection.DOWNLOAD } ?: return@LaunchedEffect
        val key = "${recent.id}:${recent.status}"
        if (key == lastNotifiedTaskKey) return@LaunchedEffect
        when (recent.status) {
            TransferStatus.DONE -> {
                lastNotifiedTaskKey = key
                onNotify("已下载「${recent.name}」到下载/Daymark")
            }
            TransferStatus.FAILED -> {
                lastNotifiedTaskKey = key
                onNotify(recent.error.ifBlank { "下载「${recent.name}」失败" })
            }
            else -> Unit
        }
    }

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

    // 默认开启文件夹/缩略图网格视图，右上角可切换列表视图
    var gridMode by remember { mutableStateOf(true) }

    // 预览弹层状态（图片灯箱 / 文本预览 / 通用文件详情）
    var previewImageEntry by remember { mutableStateOf<BrowseEntry?>(null) }
    var previewTextEntry by remember { mutableStateOf<BrowseEntry?>(null) }
    var previewInfoEntry by remember { mutableStateOf<BrowseEntry?>(null) }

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

    LaunchedEffect(query) {
        if (!loadedOnce || activeRootId.isBlank()) return@LaunchedEffect
        delay(240L)
        loadDirectory(rootId = activeRootId, rel = currentRel, q = query)
    }

    BackHandler(enabled = currentRel.isNotBlank()) {
        val parent = listing?.parentRel.orEmpty()
        currentRel = parent
        query = ""
        loadDirectory(rootId = activeRootId, rel = parent, q = "")
    }

    fun triggerDownload(entry: BrowseEntry) {
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        transfers.enqueueBrowseDownload(
            rootId = activeRootId,
            rel = entry.rel,
            name = entry.name,
            size = entry.size,
        )
        onNotify("开始下载「${entry.name}」…")
    }

    fun openDownloadedFile(savedUri: String) {
        if (savedUri.startsWith("content://")) {
            runCatching {
                val i = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(Uri.parse(savedUri), "*/*")
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                context.startActivity(i)
            }.onFailure { onNotify("文件已保存在「下载/Daymark」") }
        } else {
            onNotify("文件已保存在「下载/Daymark」")
        }
    }

    fun onEntryTap(entry: BrowseEntry) {
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        when {
            entry.isDir -> {
                currentRel = entry.rel
                query = ""
                loadDirectory(rootId = activeRootId, rel = entry.rel, q = "")
            }
            entry.isImageFile() -> previewImageEntry = entry
            entry.isTextFile() -> previewTextEntry = entry
            else -> previewInfoEntry = entry
        }
    }

    val activeRootName = roots.firstOrNull { it.id == activeRootId }?.name ?: "授权目录"
    val allItems = listing?.items.orEmpty()
    val imageItems = remember(allItems) { allItems.filter { it.isImageFile() } }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 顶栏（左侧返回 · 标题与计数 · 右侧 网格/列表 切换）
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 6.dp, end = 10.dp, top = 8.dp, bottom = 6.dp),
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
                    text = if (currentRel.isBlank()) activeRootName else currentRel.substringAfterLast('/'),
                    style = MaterialTheme.typography.titleLarge,
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = buildString {
                        append(conn.pcName.ifBlank { "电脑" })
                        append(" · 授权目录")
                        if (listing != null) append(" · ${listing!!.total} 项")
                    },
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                )
            }
            // 网格 / 列表视图切换按钮
            Surface(
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    gridMode = !gridMode
                },
                shape = CircleShape,
                color = sem.cardSurface,
                border = BorderStroke(0.5.dp, sem.subtleStroke),
                modifier = Modifier.size(38.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = if (gridMode) Icons.AutoMirrored.Outlined.ViewList else Icons.Outlined.GridView,
                        contentDescription = if (gridMode) "切换为列表视图" else "切换为文件夹网格视图",
                        tint = sem.inkPrimary,
                        modifier = Modifier.size(19.dp),
                    )
                }
            }
        }

        // 吸顶控制区：白名单文件夹快捷条 + 搜索框 + 面包屑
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
                                Row(
                                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(5.dp),
                                ) {
                                    Icon(
                                        imageVector = if (selected) Icons.Outlined.FolderOpen else Icons.Outlined.Folder,
                                        contentDescription = null,
                                        tint = if (selected) MaterialTheme.colorScheme.background else sem.linkBlue,
                                        modifier = Modifier.size(14.dp),
                                    )
                                    Text(
                                        text = r.name,
                                        style = MaterialTheme.typography.labelMedium.copy(
                                            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                        ),
                                        color = if (selected) MaterialTheme.colorScheme.background else sem.inkSecondary,
                                    )
                                }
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
                                    text = "筛选「$activeRootName」中的文件或文件夹…",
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
                    when {
                        permissionDenied -> {
                            LazyColumn(modifier = Modifier.fillMaxSize()) {
                                item {
                                    Spacer(modifier = Modifier.height(16.dp))
                                    PermissionGateCard(
                                        title = "尚未开启授权目录只读浏览",
                                        body = "请在电脑端「手机互传」右侧设备管理为当前手机开启「允许目录只读浏览」，并在下方白名单中添加允许查看的文件夹（如桌面、下载、文档）。",
                                    )
                                }
                            }
                        }
                        loadedOnce && roots.isEmpty() && errorMsg == null -> {
                            EmptyStateView(
                                icon = Icons.Outlined.FolderOpen,
                                title = "尚未配置授权目录",
                                subtitle = "请到电脑端「手机互传 → 只读浏览白名单目录」添加文件夹（系统盘与敏感目录默认隔离）",
                            )
                        }
                        !errorMsg.isNullOrBlank() && listing == null -> {
                            EmptyStateView(
                                icon = Icons.Outlined.FolderOpen,
                                title = "目录读取失败",
                                subtitle = errorMsg.orEmpty(),
                            )
                        }
                        allItems.isEmpty() && loadedOnce -> {
                            EmptyStateView(
                                icon = Icons.Outlined.Folder,
                                title = if (query.isNotBlank()) "未找到匹配文件" else "当前目录为空",
                                subtitle = if (query.isNotBlank()) "试试更换或清空筛选关键词" else "该文件夹下暂无可浏览的常规文件",
                            )
                        }
                        gridMode -> {
                            // ---- 仿 iOS Files / macOS Finder 3 列文件夹 & 缩略图网格视图 ----
                            val dirs = remember(allItems) { allItems.filter { it.isDir } }
                            val files = remember(allItems) { allItems.filter { !it.isDir } }

                            LazyVerticalGrid(
                                columns = GridCells.Fixed(3),
                                modifier = Modifier.fillMaxSize(),
                                contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 4.dp, bottom = 28.dp),
                                horizontalArrangement = Arrangement.spacedBy(10.dp),
                                verticalArrangement = Arrangement.spacedBy(12.dp),
                            ) {
                                if (dirs.isNotEmpty()) {
                                    item(span = { GridItemSpan(maxLineSpan) }) {
                                        GridSectionLabel(title = "文件夹", count = dirs.size)
                                    }
                                    items(dirs, key = { "dir:${it.rel}" }) { dir ->
                                        FolderGridTile(
                                            entry = dir,
                                            onClick = { onEntryTap(dir) },
                                        )
                                    }
                                }
                                if (files.isNotEmpty()) {
                                    item(span = { GridItemSpan(maxLineSpan) }) {
                                        GridSectionLabel(
                                            title = if (dirs.isNotEmpty()) "文件（点按预览）" else "全部文件（点按预览）",
                                            count = files.size,
                                        )
                                    }
                                    items(files, key = { "file:${it.rel}" }) { entry ->
                                        val matchedTask = tasks.firstOrNull {
                                            it.direction == TransferDirection.DOWNLOAD && it.name == entry.name
                                        }
                                        FileGridTile(
                                            repository = repository,
                                            rootId = activeRootId,
                                            entry = entry,
                                            task = matchedTask,
                                            onClick = { onEntryTap(entry) },
                                        )
                                    }
                                }
                                if (listing?.truncated == true) {
                                    item(span = { GridItemSpan(maxLineSpan) }) {
                                        Text(
                                            text = "目录条目较多，当前展示前 ${allItems.size} 项；可使用上方搜索框精准过滤",
                                            style = MaterialTheme.typography.bodySmall,
                                            color = sem.inkTertiary,
                                            modifier = Modifier.padding(top = 6.dp),
                                        )
                                    }
                                }
                            }
                        }
                        else -> {
                            // ---- 精致列表视图（同样带真实图片缩略图 + 文件夹图形 + 点击预览） ----
                            LazyColumn(
                                modifier = Modifier.fillMaxSize(),
                                contentPadding = PaddingValues(bottom = 28.dp),
                            ) {
                                item {
                                    MinimalSectionTitle(
                                        title = if (currentRel.isBlank()) activeRootName else currentRel.substringAfterLast('/'),
                                        count = listing?.total,
                                    )
                                }
                                item {
                                    GroupedListCard {
                                        allItems.forEachIndexed { idx, entry ->
                                            if (idx > 0) HairlineDivider(startIndent = 68.dp, endIndent = 16.dp)
                                            val matchedTask = if (entry.isDir) null else tasks.firstOrNull {
                                                it.direction == TransferDirection.DOWNLOAD && it.name == entry.name
                                            }
                                            BrowseEntryRow(
                                                repository = repository,
                                                rootId = activeRootId,
                                                entry = entry,
                                                task = matchedTask,
                                                onTap = { onEntryTap(entry) },
                                                onDownload = { triggerDownload(entry) },
                                                onCancelDownload = { tid -> transfers.cancel(tid) },
                                                onOpenDownloaded = ::openDownloadedFile,
                                            )
                                        }
                                    }
                                }
                                if (listing?.truncated == true) {
                                    item {
                                        Text(
                                            text = "目录条目较多，仅展示前 ${allItems.size} 项；可使用上方搜索框精准过滤",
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

    // ---- 1. 全屏图片灯箱预览（支持缩放 + 左右翻看同目录全部图片 + 一键下载原图） ----
    previewImageEntry?.let { currentImg ->
        val currentIdx = imageItems.indexOfFirst { it.rel == currentImg.rel }.coerceAtLeast(0)
        val matchedTask = tasks.firstOrNull {
            it.direction == TransferDirection.DOWNLOAD && it.name == currentImg.name
        }
        BrowseImageLightbox(
            repository = repository,
            rootId = activeRootId,
            images = if (imageItems.isNotEmpty()) imageItems else listOf(currentImg),
            initialIndex = currentIdx,
            taskFor = { entry ->
                tasks.firstOrNull { it.direction == TransferDirection.DOWNLOAD && it.name == entry.name }
            },
            onDownload = ::triggerDownload,
            onOpenDownloaded = ::openDownloadedFile,
            onDismiss = { previewImageEntry = null },
        )
        // 避免编译器提示未用
        matchedTask.let { }
    }

    // ---- 2. 文本 / 代码 / Markdown 原生预览抽屉 ----
    previewTextEntry?.let { entry ->
        val matchedTask = tasks.firstOrNull {
            it.direction == TransferDirection.DOWNLOAD && it.name == entry.name
        }
        BrowseTextPreviewSheet(
            repository = repository,
            rootId = activeRootId,
            entry = entry,
            task = matchedTask,
            onDownload = { triggerDownload(entry) },
            onCopy = { txt ->
                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText(entry.name, txt))
                onNotify("已复制文件内容")
            },
            onDismiss = { previewTextEntry = null },
        )
    }

    // ---- 3. 其他类型文件详情与下载抽屉 ----
    previewInfoEntry?.let { entry ->
        val matchedTask = tasks.firstOrNull {
            it.direction == TransferDirection.DOWNLOAD && it.name == entry.name
        }
        BrowseFileInfoSheet(
            entry = entry,
            task = matchedTask,
            onDownload = { triggerDownload(entry) },
            onCancel = { tid -> transfers.cancel(tid) },
            onOpenDownloaded = ::openDownloadedFile,
            onDismiss = { previewInfoEntry = null },
        )
    }
}

@Composable
private fun GridSectionLabel(title: String, count: Int) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 6.dp, bottom = 0.dp, start = 2.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
            color = sem.inkSecondary,
        )
        Text(
            text = "$count",
            style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
            color = sem.inkTertiary,
        )
    }
}

/** 仿 macOS / iOS Files 双层立体矢量文件夹图形（带折耳与高光顶线）。 */
@Composable
private fun FolderVectorGraphic(
    modifier: Modifier = Modifier,
    size: Dp = 54.dp,
) {
    val sem = LocalDaymarkSemantics.current
    val backColor = sem.linkBlue.copy(alpha = 0.78f)
    val frontColor = sem.linkBlue
    val highlight = Color.White.copy(alpha = 0.24f)

    Canvas(modifier = modifier.size(width = size, height = size * 0.80f)) {
        val w = this.size.width
        val h = this.size.height
        val r = w * 0.11f

        // 后层折耳文件夹背板
        val backPath = Path().apply {
            moveTo(0f, r)
            lineTo(0f, h - r)
            lineTo(w, h - r)
            lineTo(w, h * 0.24f)
            lineTo(w * 0.48f, h * 0.24f)
            lineTo(w * 0.39f, h * 0.08f)
            lineTo(r, h * 0.08f)
            close()
        }
        drawPath(backPath, color = backColor)
        drawRoundRect(
            color = backColor,
            topLeft = Offset(0f, h * 0.06f),
            size = Size(w * 0.44f, h * 0.28f),
            cornerRadius = CornerRadius(r, r),
        )
        // 前层主盖板
        drawRoundRect(
            color = frontColor,
            topLeft = Offset(0f, h * 0.22f),
            size = Size(w, h * 0.78f),
            cornerRadius = CornerRadius(r, r),
        )
        // 顶部细腻高光条
        drawRoundRect(
            color = highlight,
            topLeft = Offset(w * 0.06f, h * 0.26f),
            size = Size(w * 0.88f, h * 0.055f),
            cornerRadius = CornerRadius(r, r),
        )
    }
}

/** 网格视图中的文件夹卡片（一眼认出文件夹，触感温润）。 */
@Composable
private fun FolderGridTile(
    entry: BrowseEntry,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 8.dp, vertical = 12.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            FolderVectorGraphic(size = 52.dp)
            Text(
                text = entry.name,
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                color = sem.inkPrimary,
                maxLines = 2,
                minLines = 1,
                textAlign = TextAlign.Center,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

/** 网格视图中的文件卡片：图片显示真实 360px 缩略图，非图片显示彩色语义文件图标 + 格式徽标。 */
@Composable
private fun FileGridTile(
    repository: CompanionRepository,
    rootId: String,
    entry: BrowseEntry,
    task: TransferTask?,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val ext = entry.effectiveExt()
    val isImg = entry.isImageFile()
    val visual = fileVisualStyle(ext)
    val isDownloading = task?.status == TransferStatus.RUNNING || task?.status == TransferStatus.QUEUED
    val isDone = task?.status == TransferStatus.DONE

    var thumb by remember(rootId, entry.rel) {
        mutableStateOf(
            if (isImg) repository.getCachedBrowseImage(rootId, entry.rel, maxSide = 360) else null,
        )
    }
    LaunchedEffect(rootId, entry.rel, isImg) {
        if (isImg && thumb == null) {
            thumb = repository.fetchBrowseImage(rootId, entry.rel, maxSide = 360)
        }
    }

    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(14.dp),
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            // 上方 1:1 视觉封面区
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(1.06f)
                    .background(if (isImg) sem.iconWell else visual.container.copy(alpha = 0.55f)),
                contentAlignment = Alignment.Center,
            ) {
                if (isImg && thumb != null) {
                    Image(
                        bitmap = thumb!!.asImageBitmap(),
                        contentDescription = entry.name,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                } else {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Icon(
                            imageVector = visual.icon,
                            contentDescription = null,
                            tint = visual.tint,
                            modifier = Modifier.size(30.dp),
                        )
                        if (ext.isNotBlank()) {
                            Surface(
                                shape = RoundedCornerShape(5.dp),
                                color = sem.cardSurface.copy(alpha = 0.85f),
                            ) {
                                Text(
                                    text = ext.take(5),
                                    style = MaterialTheme.typography.labelSmall.copy(
                                        fontFamily = FontFamily.Monospace,
                                        fontSize = 9.5.sp,
                                        fontWeight = FontWeight.SemiBold,
                                    ),
                                    color = visual.tint,
                                    modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp),
                                )
                            }
                        }
                    }
                }

                // 右上角下载完成小勾标 / 格式角标
                if (isDone) {
                    Surface(
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .padding(6.dp)
                            .size(20.dp),
                        shape = CircleShape,
                        color = sem.onlineGreen,
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Icon(
                                imageVector = Icons.Rounded.Check,
                                contentDescription = "已下载",
                                tint = Color.White,
                                modifier = Modifier.size(13.dp),
                            )
                        }
                    }
                } else if (isImg && ext.isNotBlank()) {
                    Surface(
                        modifier = Modifier
                            .align(Alignment.TopEnd)
                            .padding(5.dp),
                        shape = RoundedCornerShape(5.dp),
                        color = Color.Black.copy(alpha = 0.48f),
                    ) {
                        Text(
                            text = ext.take(4),
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 9.sp,
                                fontWeight = FontWeight.Medium,
                            ),
                            color = Color.White,
                            modifier = Modifier.padding(horizontal = 4.5.dp, vertical = 1.dp),
                        )
                    }
                }

                if (isDownloading) {
                    Box(
                        modifier = Modifier
                            .align(Alignment.BottomCenter)
                            .fillMaxWidth()
                            .background(Color.Black.copy(alpha = 0.45f))
                            .padding(horizontal = 6.dp, vertical = 4.dp),
                    ) {
                        LinearProgressIndicator(
                            progress = { task?.progress ?: 0f },
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(3.dp)
                                .clip(CircleShape),
                            color = Color.White,
                            trackColor = Color.White.copy(alpha = 0.3f),
                            gapSize = 0.dp,
                            drawStopIndicator = {},
                        )
                    }
                }
            }

            // 下方紧凑文件名 + 体积
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 7.dp),
                verticalArrangement = Arrangement.spacedBy(2.dp),
            ) {
                Text(
                    text = entry.name,
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontWeight = FontWeight.Medium,
                        fontSize = 11.5.sp,
                    ),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = Formatters.size(entry.size),
                    style = MaterialTheme.typography.labelSmall.copy(
                        fontSize = 10.sp,
                        fontFeatureSettings = "tnum",
                    ),
                    color = sem.inkTertiary,
                    maxLines = 1,
                )
            }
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
    repository: CompanionRepository,
    rootId: String,
    entry: BrowseEntry,
    task: TransferTask? = null,
    onTap: () -> Unit,
    onDownload: () -> Unit,
    onCancelDownload: (String) -> Unit = {},
    onOpenDownloaded: (String) -> Unit = {},
) {
    val sem = LocalDaymarkSemantics.current
    val isDownloading = task?.status == TransferStatus.RUNNING || task?.status == TransferStatus.QUEUED
    val isDone = task?.status == TransferStatus.DONE
    val isFailed = task?.status == TransferStatus.FAILED
    val isImg = entry.isImageFile()
    val visual = fileVisualStyle(entry.effectiveExt())

    var thumb by remember(rootId, entry.rel) {
        mutableStateOf(
            if (isImg) repository.getCachedBrowseImage(rootId, entry.rel, maxSide = 360) else null,
        )
    }
    LaunchedEffect(rootId, entry.rel, isImg) {
        if (isImg && thumb == null) {
            thumb = repository.fetchBrowseImage(rootId, entry.rel, maxSide = 360)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onTap)
            .padding(horizontal = 16.dp, vertical = 11.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            when {
                entry.isDir -> {
                    Box(
                        modifier = Modifier.size(40.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        FolderVectorGraphic(size = 34.dp)
                    }
                }
                isImg && thumb != null -> {
                    Image(
                        bitmap = thumb!!.asImageBitmap(),
                        contentDescription = entry.name,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier
                            .size(40.dp)
                            .clip(RoundedCornerShape(10.dp))
                            .background(sem.iconWell),
                    )
                }
                else -> {
                    IconSquircle(
                        icon = visual.icon,
                        tint = visual.tint,
                        containerColor = visual.container,
                        size = 40.dp,
                        iconSize = 20.dp,
                        cornerRadius = 10.dp,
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
                    text = when {
                        isDownloading -> buildString {
                            append("下载中 ${((task?.progress ?: 0f) * 100).toInt()}%")
                            val spd = task?.speedBytesPerSec ?: 0L
                            if (spd > 0L) append(" · ${Formatters.speed(spd)}")
                        }
                        isFailed && !task?.error.isNullOrBlank() -> task!!.error
                        isDone -> "已保存到下载/Daymark · 点此预览或打开"
                        else -> buildString {
                            if (entry.isDir) append("文件夹") else append(Formatters.size(entry.size))
                            if (entry.mtimeMs > 0L) {
                                append(" · ")
                                append(Formatters.relativeTime(entry.mtimeMs))
                            }
                        }
                    },
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = when {
                        isDownloading -> sem.linkBlue
                        isFailed -> sem.offlineRed
                        isDone -> sem.onlineGreen
                        else -> sem.inkTertiary
                    },
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp),
                )
            }
            Spacer(modifier = Modifier.width(10.dp))
            when {
                entry.isDir -> {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                        contentDescription = "进入文件夹",
                        tint = sem.inkTertiary,
                        modifier = Modifier.size(20.dp),
                    )
                }
                isDownloading -> {
                    Surface(
                        onClick = { task?.id?.let(onCancelDownload) },
                        shape = CircleShape,
                        color = sem.offlineRedSoft,
                    ) {
                        Text(
                            text = "取消",
                            style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                            color = sem.offlineRed,
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                        )
                    }
                }
                isDone -> {
                    Surface(
                        onClick = { onOpenDownloaded(task?.savedUri.orEmpty()) },
                        shape = CircleShape,
                        color = sem.onlineGreenSoft,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(3.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.Check,
                                contentDescription = "已下载",
                                tint = sem.onlineGreen,
                                modifier = Modifier.size(13.dp),
                            )
                            Text(
                                text = "打开",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.SemiBold),
                                color = sem.onlineGreen,
                            )
                        }
                    }
                }
                else -> {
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
                                text = if (isFailed) "重试" else "下载",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                                color = sem.inkPrimary,
                            )
                        }
                    }
                }
            }
        }
        if (isDownloading) {
            Spacer(modifier = Modifier.height(8.dp))
            LinearProgressIndicator(
                progress = { task?.progress ?: 0f },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(3.dp)
                    .clip(CircleShape),
                color = sem.linkBlue,
                trackColor = sem.pillTrack,
                gapSize = 0.dp,
                drawStopIndicator = {},
            )
        }
    }
}

/** 全屏暗色图片灯箱预览：秒开缩略图占位 → 渐进升级 1600px 高清图，支持双指缩放/双击放大/上一张下一张/下载原图。 */
@Composable
private fun BrowseImageLightbox(
    repository: CompanionRepository,
    rootId: String,
    images: List<BrowseEntry>,
    initialIndex: Int,
    taskFor: (BrowseEntry) -> TransferTask?,
    onDownload: (BrowseEntry) -> Unit,
    onOpenDownloaded: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    var index by remember { mutableIntStateOf(initialIndex.coerceIn(0, (images.size - 1).coerceAtLeast(0))) }
    val entry = images[index]
    var scale by remember(index) { mutableFloatStateOf(1f) }
    var offset by remember(index) { mutableStateOf(Offset.Zero) }

    var hiRes by remember(entry.rel) {
        mutableStateOf<Bitmap?>(
            repository.getCachedBrowseImage(rootId, entry.rel, maxSide = 1600)
                ?: repository.getCachedBrowseImage(rootId, entry.rel, maxSide = 360),
        )
    }
    var loadingHiRes by remember(entry.rel) { mutableStateOf(false) }

    LaunchedEffect(entry.rel) {
        val cachedHi = repository.getCachedBrowseImage(rootId, entry.rel, maxSide = 1600)
        if (cachedHi != null) {
            hiRes = cachedHi
            loadingHiRes = false
        } else {
            loadingHiRes = true
            val fetched = repository.fetchBrowseImage(rootId, entry.rel, maxSide = 1600)
            if (fetched != null) hiRes = fetched
            loadingHiRes = false
        }
    }

    val task = taskFor(entry)
    val isDownloading = task?.status == TransferStatus.RUNNING || task?.status == TransferStatus.QUEUED
    val isDone = task?.status == TransferStatus.DONE

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0xFF0A0B0E)),
        ) {
            // 中央可缩放画布
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .pointerInput(index) {
                        detectTransformGestures { _, pan, zoom, _ ->
                            val nextScale = (scale * zoom).coerceIn(1f, 4.5f)
                            scale = nextScale
                            offset = if (nextScale > 1.02f) offset + pan else Offset.Zero
                        }
                    }
                    .pointerInput(index) {
                        detectTapGestures(
                            onDoubleTap = {
                                if (scale > 1.1f) {
                                    scale = 1f
                                    offset = Offset.Zero
                                } else {
                                    scale = 2.4f
                                }
                            },
                        )
                    },
                contentAlignment = Alignment.Center,
            ) {
                if (hiRes != null) {
                    Image(
                        bitmap = hiRes!!.asImageBitmap(),
                        contentDescription = entry.name,
                        contentScale = ContentScale.Fit,
                        modifier = Modifier
                            .fillMaxSize()
                            .graphicsLayer {
                                scaleX = scale
                                scaleY = scale
                                translationX = offset.x
                                translationY = offset.y
                            },
                    )
                }
                if (loadingHiRes) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(28.dp),
                        strokeWidth = 2.4.dp,
                        color = Color.White.copy(alpha = 0.85f),
                    )
                }
            }

            // 顶栏（关闭 · 索引计数 · 文件名）
            Row(
                modifier = Modifier
                    .align(Alignment.TopCenter)
                    .fillMaxWidth()
                    .background(Color.Black.copy(alpha = 0.52f))
                    .statusBarsPadding()
                    .padding(horizontal = 10.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconButton(onClick = onDismiss) {
                    Icon(Icons.Rounded.Close, contentDescription = "关闭预览", tint = Color.White)
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = entry.name,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Medium),
                        color = Color.White,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = "${index + 1} / ${images.size} · ${Formatters.size(entry.size)}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = Color.White.copy(alpha = 0.72f),
                    )
                }
            }

            // 底部操作栏（上一张 · 下载原图 · 下一张）
            Row(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .background(Color.Black.copy(alpha = 0.58f))
                    .navigationBarsPadding()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Surface(
                    onClick = { if (index > 0) index-- },
                    enabled = index > 0,
                    shape = CircleShape,
                    color = Color.White.copy(alpha = if (index > 0) 0.16f else 0.06f),
                    modifier = Modifier.size(42.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            Icons.AutoMirrored.Rounded.KeyboardArrowLeft,
                            contentDescription = "上一张",
                            tint = Color.White.copy(alpha = if (index > 0) 1f else 0.35f),
                        )
                    }
                }

                Surface(
                    onClick = {
                        when {
                            isDone && !task?.savedUri.isNullOrBlank() -> onOpenDownloaded(task!!.savedUri)
                            !isDownloading -> onDownload(entry)
                        }
                    },
                    shape = CircleShape,
                    color = Color.White,
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 18.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = if (isDone) Icons.Rounded.Check else Icons.Outlined.Download,
                            contentDescription = null,
                            tint = Color(0xFF111318),
                            modifier = Modifier.size(16.dp),
                        )
                        Text(
                            text = when {
                                isDownloading -> "下载中 ${((task?.progress ?: 0f) * 100).toInt()}%"
                                isDone -> "已保存 · 打开"
                                else -> "下载原图"
                            },
                            style = MaterialTheme.typography.labelLarge.copy(
                                fontWeight = FontWeight.SemiBold,
                                fontFeatureSettings = "tnum",
                            ),
                            color = Color(0xFF111318),
                        )
                    }
                }

                Surface(
                    onClick = { if (index < images.lastIndex) index++ },
                    enabled = index < images.lastIndex,
                    shape = CircleShape,
                    color = Color.White.copy(alpha = if (index < images.lastIndex) 0.16f else 0.06f),
                    modifier = Modifier.size(42.dp),
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                            contentDescription = "下一张",
                            tint = Color.White.copy(alpha = if (index < images.lastIndex) 1f else 0.35f),
                        )
                    }
                }
            }
        }
    }
}

/** 文本 / 代码 / Markdown / JSON 文件原生只读预览抽屉。 */
@Composable
private fun BrowseTextPreviewSheet(
    repository: CompanionRepository,
    rootId: String,
    entry: BrowseEntry,
    task: TransferTask?,
    onDownload: () -> Unit,
    onCopy: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var preview by remember(entry.rel) { mutableStateOf<BrowseTextPreview?>(null) }
    var loading by remember(entry.rel) { mutableStateOf(true) }
    var err by remember(entry.rel) { mutableStateOf<String?>(null) }

    LaunchedEffect(entry.rel) {
        loading = true
        err = null
        when (val r = repository.fetchBrowseTextPreview(rootId, entry.rel)) {
            is AppResult.Success -> preview = r.data
            is AppResult.Failure -> err = r.message
        }
        loading = false
    }

    val isCode = entry.effectiveExt() !in setOf("TXT", "MD", "MARKDOWN")

    DaymarkSheetScaffold(
        title = entry.name,
        subtitle = buildString {
            append(Formatters.size(entry.size))
            preview?.let {
                append(" · ${it.lines} 行")
                if (it.truncated) append("（仅展示前 128 KB）")
            }
        },
        onDismiss = onDismiss,
    ) {
        when {
            loading -> {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(180.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(24.dp),
                        strokeWidth = 2.2.dp,
                        color = sem.inkPrimary,
                    )
                }
            }
            !err.isNullOrBlank() -> {
                Text(
                    text = err.orEmpty(),
                    style = MaterialTheme.typography.bodyMedium,
                    color = sem.offlineRed,
                    modifier = Modifier.padding(vertical = 12.dp),
                )
            }
            preview != null -> {
                Surface(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 140.dp, max = 420.dp),
                    shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.background,
                    border = BorderStroke(0.5.dp, sem.subtleStroke),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .verticalScroll(rememberScrollState())
                            .padding(14.dp),
                    ) {
                        SelectionContainer {
                            Text(
                                text = preview!!.text.ifBlank { "（空文件）" },
                                style = MaterialTheme.typography.bodySmall.copy(
                                    fontFamily = if (isCode) FontFamily.Monospace else FontFamily.Default,
                                    lineHeight = 20.sp,
                                ),
                                color = sem.inkPrimary,
                            )
                        }
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(14.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (!preview?.text.isNullOrBlank()) {
                Surface(
                    onClick = { onCopy(preview!!.text) },
                    modifier = Modifier
                        .weight(1f)
                        .height(46.dp),
                    shape = RoundedCornerShape(12.dp),
                    color = sem.iconWell,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.Center,
                    ) {
                        Icon(Icons.Outlined.ContentCopy, contentDescription = null, tint = sem.inkPrimary, modifier = Modifier.size(16.dp))
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("复制内容", style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
                    }
                }
            }
            val downloading = task?.status == TransferStatus.RUNNING || task?.status == TransferStatus.QUEUED
            Button(
                onClick = onDownload,
                enabled = !downloading,
                modifier = Modifier
                    .weight(1f)
                    .height(46.dp),
                shape = RoundedCornerShape(12.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = sem.inkPrimary,
                    contentColor = MaterialTheme.colorScheme.background,
                ),
            ) {
                Icon(Icons.Outlined.Download, contentDescription = null, modifier = Modifier.size(16.dp))
                Spacer(modifier = Modifier.width(6.dp))
                Text(
                    text = if (downloading) "下载中 ${((task?.progress ?: 0f) * 100).toInt()}%" else "下载原文件",
                    style = MaterialTheme.typography.labelLarge,
                )
            }
        }
    }
}

/** 非图片/文本文件的详情与下载抽屉（PDF / 视频 / 音频 / 压缩包等）。 */
@Composable
private fun BrowseFileInfoSheet(
    entry: BrowseEntry,
    task: TransferTask?,
    onDownload: () -> Unit,
    onCancel: (String) -> Unit,
    onOpenDownloaded: (String) -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val ext = entry.effectiveExt()
    val visual = fileVisualStyle(ext)
    val isDownloading = task?.status == TransferStatus.RUNNING || task?.status == TransferStatus.QUEUED
    val isDone = task?.status == TransferStatus.DONE

    DaymarkSheetScaffold(
        title = "文件详情",
        subtitle = "暂不支持应用内直接渲染此格式，下载后可用手机系统应用打开",
        onDismiss = onDismiss,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
            border = BorderStroke(0.5.dp, sem.subtleStroke),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                IconSquircle(
                    icon = visual.icon,
                    tint = visual.tint,
                    containerColor = visual.container,
                    size = 46.dp,
                    iconSize = 24.dp,
                    cornerRadius = 12.dp,
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(
                        text = entry.name,
                        style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.SemiBold),
                        color = sem.inkPrimary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Text(
                        text = buildString {
                            if (ext.isNotBlank()) append("$ext · ")
                            append(Formatters.size(entry.size))
                            if (entry.mtimeMs > 0L) append(" · ${Formatters.relativeTime(entry.mtimeMs)}")
                        },
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkSecondary,
                    )
                }
            }
        }
        if (isDownloading) {
            Spacer(modifier = Modifier.height(12.dp))
            LinearProgressIndicator(
                progress = { task?.progress ?: 0f },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(5.dp)
                    .clip(CircleShape),
                color = sem.linkBlue,
                trackColor = sem.pillTrack,
                gapSize = 0.dp,
                drawStopIndicator = {},
            )
        }
        Spacer(modifier = Modifier.height(14.dp))
        Button(
            onClick = {
                when {
                    isDownloading -> task?.id?.let(onCancel)
                    isDone && !task?.savedUri.isNullOrBlank() -> onOpenDownloaded(task!!.savedUri)
                    else -> onDownload()
                }
            },
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp),
            shape = RoundedCornerShape(13.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = if (isDownloading) sem.offlineRed else sem.inkPrimary,
                contentColor = Color.White,
            ),
        ) {
            Icon(
                imageVector = when {
                    isDownloading -> Icons.Rounded.Close
                    isDone -> Icons.Rounded.Check
                    else -> Icons.Outlined.Download
                },
                contentDescription = null,
                modifier = Modifier.size(18.dp),
            )
            Spacer(modifier = Modifier.width(6.dp))
            Text(
                text = when {
                    isDownloading -> "取消下载（${((task?.progress ?: 0f) * 100).toInt()}%）"
                    isDone -> "已下载 · 立即打开"
                    else -> "下载到手机"
                },
                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
            )
        }
    }
}
