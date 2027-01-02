package com.daymark.companion.ui.transfer

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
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
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.CameraAlt
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.DocumentScanner
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.PhotoLibrary
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.UploadFile
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.OpenInBrowser
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.ClipboardEntry
import com.daymark.companion.domain.model.OcrResult
import com.daymark.companion.domain.model.SharedFileItem
import com.daymark.companion.domain.model.TransferDirection
import com.daymark.companion.domain.model.TransferStatus
import com.daymark.companion.domain.model.TransferTask
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.FloatingInputBar
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IosSwitch
import com.daymark.companion.ui.components.SheetActionButton
import com.daymark.companion.ui.components.ShimmerLine
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.TransferFullPageSkeleton
import com.daymark.companion.ui.components.rememberShimmerBrush
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.InlineLinkRow
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.MinimalTopHeader
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.pair.QrScannerDialog
import com.daymark.companion.ui.records.VoiceCaptureSheet
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.worker.TransferCoordinator
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.io.File

private val WORKBENCH_DESTINATIONS = listOf(
    "inbox" to "收件箱",
    "image_work" to "图片工作台",
    "pdf_work" to "PDF 工具",
    "media_work" to "音视频工作台",
    "files" to "仅存目录",
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TransferScreen(
    repository: CompanionRepository,
    transfers: TransferCoordinator,
    onAddPc: () -> Unit,
    onOpenSettings: () -> Unit,
    onNotify: (String) -> Unit,
    ocrTriggerNonce: Int = 0,
    onConsumeOcrTrigger: () -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    val sem = LocalDaymarkSemantics.current

    val conn by repository.connection.collectAsState()
    val pcs by repository.store.pcs.collectAsState()
    val activePcId by repository.store.activePcId.collectAsState()
    val tasks by transfers.tasks.collectAsState()

    var refreshing by remember { mutableStateOf(false) }
    var initialLoaded by remember { mutableStateOf(repository.hasTransferCache()) }
    var sharedFiles by remember { mutableStateOf(repository.getCachedSharedFiles()) }
    var sharedExpanded by remember { mutableStateOf(false) }
    var clips by remember { mutableStateOf(repository.getCachedClips()) }
    var clipsExpanded by remember { mutableStateOf(false) }
    var copiedClipIndex by remember { mutableStateOf<Int?>(null) }
    var quickText by remember { mutableStateOf("") }
    var sendingText by remember { mutableStateOf(false) }

    var showBarcodeGun by remember { mutableStateOf(false) }
    var scannedBarcode by remember { mutableStateOf<String?>(null) }
    var uploadDest by remember { mutableStateOf("inbox") }
    var showVoiceCapture by remember { mutableStateOf(false) }

    var showOcrChooser by remember { mutableStateOf(false) }
    var ocrLoading by remember { mutableStateOf(false) }
    var ocrTranslate by remember { mutableStateOf(false) }
    var ocrResult by remember { mutableStateOf<OcrResult?>(null) }
    var pendingCameraUri by remember { mutableStateOf<Uri?>(null) }

    LaunchedEffect(ocrTriggerNonce) {
        if (ocrTriggerNonce > 0) {
            showOcrChooser = true
            onConsumeOcrTrigger()
        }
    }

    fun refreshAll(manual: Boolean = false) {
        scope.launch {
            refreshing = true
            val st = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val status = repository.refreshStatus()
                var latestFiles = sharedFiles
                var latestClips = clips
                if (status.online) {
                    (repository.fetchSharedFiles() as? AppResult.Success)?.let { latestFiles = it.data }
                    (repository.fetchClipboard() as? AppResult.Success)?.let { latestClips = it.data }
                    repository.saveTransferCache(latestFiles, latestClips)
                }
                minShimmer?.await()
                sharedFiles = latestFiles
                clips = latestClips
                status
            }
            refreshing = false
            initialLoaded = true
            if (manual) {
                onNotify(if (st.online) "已刷新" else "电脑当前离线")
            }
        }
    }

    LaunchedEffect(activePcId, pcs.size) {
        if (repository.hasTransferCache()) {
            sharedFiles = repository.getCachedSharedFiles()
            clips = repository.getCachedClips()
            initialLoaded = true
        } else {
            refreshAll(manual = false)
        }
    }

    LaunchedEffect(copiedClipIndex) {
        if (copiedClipIndex != null) {
            delay(1500)
            copiedClipIndex = null
        }
    }

    val filePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.OpenMultipleDocuments()
    ) { uris ->
        if (uris.isNotEmpty()) {
            val destLabel = WORKBENCH_DESTINATIONS.firstOrNull { it.first == uploadDest }?.second ?: "电脑"
            transfers.enqueueUploads(uris, nextAction = uploadDest, source = "app")
            onNotify("已发往$destLabel：${uris.size} 个文件")
        }
    }

    val mediaPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickMultipleVisualMedia(maxItems = 20)
    ) { uris ->
        if (uris.isNotEmpty()) {
            val destLabel = WORKBENCH_DESTINATIONS.firstOrNull { it.first == uploadDest }?.second ?: "电脑"
            transfers.enqueueUploads(uris, nextAction = uploadDest, source = "gallery")
            onNotify("已发往$destLabel：${uris.size} 个原图 / 视频")
        }
    }

    fun runOcrFromUri(uri: Uri) {
        scope.launch {
            ocrLoading = true
            val b64 = encodeImageUriToBase64(context, uri)
            if (b64 == null) {
                ocrLoading = false
                onNotify("读取图片失败")
                return@launch
            }
            when (val res = repository.runOcr(b64, translate = ocrTranslate, target = "none")) {
                is AppResult.Success -> ocrResult = res.data
                is AppResult.Failure -> onNotify(res.message)
            }
            ocrLoading = false
        }
    }

    val ocrGalleryPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.PickVisualMedia()
    ) { uri -> if (uri != null) runOcrFromUri(uri) }

    val ocrCameraLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.TakePicture()
    ) { ok ->
        val u = pendingCameraUri
        if (ok && u != null) runOcrFromUri(u)
    }

    fun launchOcrCamera() {
        val f = File(context.cacheDir, "ocr_${System.currentTimeMillis()}.jpg")
        val uri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", f)
        pendingCameraUri = uri
        ocrCameraLauncher.launch(uri)
    }

    val trimmed = quickText.trim()
    val isUrl = trimmed.startsWith("http://") || trimmed.startsWith("https://")

    fun submitQuick() {
        if (trimmed.isEmpty()) {
            filePicker.launch(arrayOf("*/*"))
            return
        }
        if (sendingText) return
        scope.launch {
            sendingText = true
            val res = if (isUrl) repository.openUrl(trimmed) else repository.pushClipboard(trimmed)
            when (res) {
                is AppResult.Success -> {
                    quickText = ""
                    onNotify(res.data)
                }
                is AppResult.Failure -> onNotify(res.message)
            }
            sendingText = false
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .statusBarsPadding()
            .imePadding(),
    ) {
        MinimalTopHeader(
            title = "互传",
            trailing = {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    IconButton(onClick = { showVoiceCapture = true }, modifier = Modifier.size(44.dp)) {
                        Icon(
                            imageVector = Icons.Outlined.Mic,
                            contentDescription = "语音速记",
                            tint = sem.inkPrimary,
                            modifier = Modifier.size(21.dp),
                        )
                    }
                    IconButton(onClick = onOpenSettings, modifier = Modifier.size(48.dp)) {
                        Icon(
                            imageVector = Icons.Outlined.Settings,
                            contentDescription = "设置",
                            tint = sem.inkPrimary,
                            modifier = Modifier.size(22.dp),
                        )
                    }
                }
            },
        )

        DaymarkPullRefresh(
            isRefreshing = refreshing,
            onRefresh = { refreshAll(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = refreshing,
                skeleton = { TransferFullPageSkeleton() },
                content = {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 16.dp),
            ) {
            // ---- 电脑连接列表（对齐极简风格：绿/红小圆点 + 名称 + 延迟）----
            item { MinimalSectionTitle(title = "电脑") }
            item {
                pcs.forEachIndexed { idx, pc ->
                    val isCurrent = pc.pcId == activePcId || (activePcId.isBlank() && idx == 0)
                    val isOnline = isCurrent && conn.online
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable {
                                if (!isCurrent) repository.store.setActivePc(pc.pcId)
                                refreshAll()
                            }
                            .padding(horizontal = 20.dp, vertical = 12.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        StatusDot(
                            color = when {
                                isOnline -> sem.onlineGreen
                                isCurrent && !refreshing -> sem.offlineRed
                                else -> sem.inkTertiary
                            },
                            modifier = Modifier.padding(top = 7.dp),
                        )
                        Spacer(modifier = Modifier.width(15.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = pc.pcName,
                                    style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                                    color = sem.inkPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(modifier = Modifier.width(8.dp))
                                Text(
                                    text = when {
                                        isOnline -> "${conn.latencyMs ?: 1}ms · 在线"
                                        isCurrent && refreshing -> "连接中…"
                                        isCurrent -> "已离线"
                                        else -> "点击切换"
                                    },
                                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                    color = when {
                                        isOnline -> sem.onlineGreen
                                        isCurrent && !refreshing -> sem.offlineRed
                                        else -> sem.inkTertiary
                                    },
                                )
                            }
                            Text(
                                text = when {
                                    isCurrent && !isOnline && !refreshing -> "请确认电脑日迹伴侣已开启且处于同一网络"
                                    isOnline -> "${if (conn.usingRemote) "远程通道" else "局域网"} · ${pc.lanHost}:${pc.lanPort}"
                                    else -> "${pc.lanHost}:${pc.lanPort}"
                                },
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = sem.inkSecondary,
                                modifier = Modifier.padding(top = 2.dp),
                            )
                        }
                    }
                }
                InlineLinkRow(
                    icon = Icons.Rounded.Add,
                    label = "配对电脑",
                    onClick = onAddPc,
                )
            }

            // ---- 活跃传输队列 ----
            if (tasks.isNotEmpty()) {
                item {
                    MinimalSectionTitle(
                        title = "传输队列",
                        count = tasks.size,
                        trailing = {
                            if (tasks.any { it.status != TransferStatus.RUNNING && it.status != TransferStatus.QUEUED }) {
                                TextButton(onClick = { transfers.clearFinished() }) {
                                    Text("清除已完成", color = sem.inkSecondary, style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        },
                    )
                    GroupedListCard {
                        tasks.forEachIndexed { idx, task ->
                            if (idx > 0) HairlineDivider()
                            TransferRowContent(
                                task = task,
                                onCancel = { transfers.cancel(task.id) },
                                onOpen = {
                                    if (task.savedUri.startsWith("content://")) {
                                        runCatching {
                                            val i = Intent(Intent.ACTION_VIEW).apply {
                                                setDataAndType(Uri.parse(task.savedUri), "*/*")
                                                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                                            }
                                            context.startActivity(i)
                                        }.onFailure { onNotify("已保存到「下载/Daymark」") }
                                    } else {
                                        onNotify("已保存到「下载/Daymark」")
                                    }
                                },
                            )
                        }
                    }
                }
            }

            // ---- 快捷操作坞 ----
            item {
                MinimalSectionTitle(title = "快捷操作")
                GroupedListCard {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 6.dp, vertical = 12.dp),
                        horizontalArrangement = Arrangement.SpaceEvenly,
                    ) {
                        QuickDockItem(
                            icon = Icons.Outlined.UploadFile,
                            label = "发文件",
                            onClick = { filePicker.launch(arrayOf("*/*")) },
                            modifier = Modifier.weight(1f),
                        )
                        QuickDockItem(
                            icon = Icons.Outlined.PhotoLibrary,
                            label = "原图视频",
                            onClick = {
                                mediaPicker.launch(
                                    PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageAndVideo)
                                )
                            },
                            modifier = Modifier.weight(1f),
                        )
                        QuickDockItem(
                            icon = Icons.Outlined.DocumentScanner,
                            label = "拍图 OCR",
                            onClick = { showOcrChooser = true },
                            modifier = Modifier.weight(1f),
                        )
                        QuickDockItem(
                            icon = Icons.Outlined.QrCodeScanner,
                            label = "扫码枪",
                            onClick = { showBarcodeGun = true },
                            modifier = Modifier.weight(1f),
                        )
                    }
                    HairlineDivider(startIndent = 14.dp, endIndent = 14.dp)
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState())
                            .padding(horizontal = 12.dp, vertical = 9.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = "直通",
                            style = MaterialTheme.typography.labelSmall,
                            color = sem.inkTertiary,
                            modifier = Modifier.padding(end = 2.dp),
                        )
                        WORKBENCH_DESTINATIONS.forEach { (key, label) ->
                            val selected = uploadDest == key
                            Surface(
                                onClick = {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    uploadDest = key
                                },
                                shape = CircleShape,
                                color = if (selected) sem.inkPrimary else MaterialTheme.colorScheme.background,
                                border = if (selected) null else BorderStroke(0.5.dp, sem.subtleStroke),
                            ) {
                                Text(
                                    text = label,
                                    style = MaterialTheme.typography.labelSmall.copy(
                                        fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal,
                                    ),
                                    color = if (selected) MaterialTheme.colorScheme.background else sem.inkSecondary,
                                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                                )
                            }
                        }
                    }
                }
            }

            // ---- 电脑共享文件 ----
            item { MinimalSectionTitle(title = "电脑共享", count = sharedFiles.size) }
            if (sharedFiles.isEmpty()) {
                item {
                    GroupedListCard {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 16.dp, vertical = 18.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            IconSquircle(icon = Icons.Outlined.FolderOpen, tint = sem.inkTertiary)
                            Column {
                                Text("暂无共享文件", style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                                Text("在电脑端添加共享文件后可一键高速下载", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                            }
                        }
                    }
                }
            } else {
                item {
                    val visibleShared = if (sharedExpanded) sharedFiles else sharedFiles.take(5)
                    GroupedListCard {
                        visibleShared.forEachIndexed { idx, item ->
                            if (idx > 0) HairlineDivider(startIndent = 68.dp)
                            val ext = remember(item.name) { Formatters.fileExtLabel(item.name) }
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        transfers.enqueueDownload(item)
                                        onNotify("开始下载：${item.name}")
                                    }
                                    .padding(horizontal = 16.dp, vertical = 12.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Box(
                                    modifier = Modifier
                                        .size(40.dp)
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(sem.iconWell),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Text(
                                        text = ext,
                                        style = MaterialTheme.typography.labelSmall.copy(
                                            fontSize = 10.sp,
                                            fontWeight = FontWeight.Bold,
                                            fontFamily = FontFamily.Monospace,
                                        ),
                                        color = sem.inkSecondary,
                                    )
                                }
                                Spacer(modifier = Modifier.width(12.dp))
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = item.name,
                                        style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                                        color = sem.inkPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    Text(
                                        text = Formatters.size(item.size),
                                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                        color = sem.inkSecondary,
                                    )
                                }
                                Spacer(modifier = Modifier.width(8.dp))
                                Surface(
                                    shape = CircleShape,
                                    color = sem.linkBlueSoft,
                                ) {
                                    Text(
                                        text = "下载",
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                        color = sem.linkBlue,
                                        modifier = Modifier.padding(horizontal = 14.dp, vertical = 7.dp),
                                    )
                                }
                            }
                        }
                        if (sharedFiles.size > 5) {
                            HairlineDivider()
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { sharedExpanded = !sharedExpanded }
                                    .padding(vertical = 12.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = if (sharedExpanded) "收起列表" else "展开更多（剩余 ${sharedFiles.size - 5} 个）",
                                    style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                                    color = sem.linkBlue,
                                )
                            }
                        }
                    }
                }
            }

            // ---- 电脑最近剪贴板 ----
            if (clips.isNotEmpty()) {
                item { MinimalSectionTitle(title = "电脑剪贴板", count = clips.size) }
                item {
                    val visibleClips = if (clipsExpanded) clips.take(30) else clips.take(5)
                    GroupedListCard {
                        visibleClips.forEachIndexed { idx, clip ->
                            if (idx > 0) HairlineDivider()
                            val copied = copiedClipIndex == idx
                            val iconTint by animateColorAsState(
                                targetValue = if (copied) sem.onlineGreen else sem.inkTertiary,
                                animationSpec = tween(DaymarkMotion.STATE_MS),
                                label = "clipTint",
                            )
                            val display = clip.preview.ifBlank { clip.text }
                            val isCodeLike = display.startsWith("http") || display.contains("&&") || display.startsWith("adb ")
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                        copyToPhoneClipboard(context, clip.text)
                                        copiedClipIndex = idx
                                        onNotify("已复制到手机剪贴板")
                                    }
                                    .padding(horizontal = 16.dp, vertical = 13.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text(
                                    text = display,
                                    style = MaterialTheme.typography.bodyMedium.copy(
                                        fontFamily = if (isCodeLike) FontFamily.Monospace else FontFamily.Default,
                                        fontSize = if (isCodeLike) 13.sp else 14.sp,
                                    ),
                                    color = sem.inkPrimary,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f),
                                )
                                Spacer(modifier = Modifier.width(12.dp))
                                Icon(
                                    imageVector = if (copied) Icons.Rounded.Check else Icons.Outlined.ContentCopy,
                                    contentDescription = "复制",
                                    tint = iconTint,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                        if (clips.size > 5) {
                            HairlineDivider()
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable { clipsExpanded = !clipsExpanded }
                                    .padding(vertical = 12.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = if (clipsExpanded) "收起记录" else "展开更多（剩余 ${(clips.size.coerceAtMost(30) - 5).coerceAtLeast(0)} 条）",
                                    style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                                    color = sem.linkBlue,
                                )
                            }
                        }
                    }
                }
            }
        }
                },
            )
        }

        // ---- 底部悬浮胶囊 ----
        FloatingInputBar(
            value = quickText,
            onValueChange = { quickText = it },
            placeholder = "发文字、链接，或点 + 选文件",
            actionIcon = if (trimmed.isNotEmpty()) Icons.AutoMirrored.Rounded.Send else Icons.Rounded.Add,
            actionContentDescription = if (trimmed.isNotEmpty()) "发送" else "选择文件",
            actionTint = if (trimmed.isNotEmpty()) sem.linkBlue else sem.inkPrimary,
            onActionClick = { submitQuick() },
            onSubmit = { submitQuick() },
            leadingContent = {
                Icon(
                    imageVector = if (isUrl) Icons.Rounded.OpenInBrowser else Icons.Outlined.ContentPaste,
                    contentDescription = if (isUrl) "在电脑打开链接" else "粘贴剪贴板",
                    tint = if (isUrl) sem.linkBlue else sem.inkSecondary,
                    modifier = Modifier
                        .size(20.dp)
                        .clickable {
                            if (isUrl) {
                                submitQuick()
                            } else {
                                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                val txt = cm.primaryClip?.getItemAt(0)?.coerceToText(context)?.toString()
                                if (!txt.isNullOrBlank()) quickText = txt else onNotify("手机剪贴板为空")
                            }
                        },
                )
            },
        )
    }

    // ---- 扫码枪 & OCR 弹窗 ----
    if (showVoiceCapture) {
        VoiceCaptureSheet(
            repository = repository,
            onDismiss = { showVoiceCapture = false },
            onCommitted = { _, msg ->
                showVoiceCapture = false
                onNotify(msg)
            },
            onNotify = onNotify,
        )
    }

    if (showBarcodeGun) {
        QrScannerDialog(
            title = "无线扫码枪",
            hint = "扫描任意二维码或条形码，结果直达电脑",
            onResult = { code ->
                showBarcodeGun = false
                scannedBarcode = code
            },
            onDismiss = { showBarcodeGun = false },
        )
    }

    scannedBarcode?.let { code ->
        val isLink = code.startsWith("http://") || code.startsWith("https://")
        DaymarkSheetScaffold(
            title = if (isLink) "扫描到链接" else "扫码结果",
            subtitle = if (isLink) "可在电脑默认浏览器直接打开，或发送到剪贴板" else "内容已识别，选择后续操作",
            onDismiss = { scannedBarcode = null },
        ) {
            SelectionContainer {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .padding(14.dp),
                ) {
                    Text(
                        text = code,
                        style = MaterialTheme.typography.bodyMedium.copy(
                            fontFamily = if (isLink) FontFamily.Monospace else FontFamily.Default,
                            lineHeight = 21.sp,
                        ),
                        color = sem.inkPrimary,
                    )
                }
            }
            Spacer(modifier = Modifier.height(16.dp))
            if (isLink) {
                Button(
                    onClick = {
                        scannedBarcode = null
                        scope.launch {
                            when (val r = repository.openUrl(code)) {
                                is AppResult.Success -> onNotify(r.data)
                                is AppResult.Failure -> onNotify(r.message)
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = sem.inkPrimary,
                        contentColor = MaterialTheme.colorScheme.background,
                    ),
                ) {
                    Icon(Icons.Rounded.OpenInBrowser, contentDescription = null, modifier = Modifier.size(18.dp))
                    Spacer(modifier = Modifier.width(6.dp))
                    Text("在电脑浏览器打开", style = MaterialTheme.typography.labelLarge)
                }
                Spacer(modifier = Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    SheetActionButton(
                        icon = Icons.Outlined.ContentPaste,
                        label = "发剪贴板",
                        onClick = {
                            scannedBarcode = null
                            scope.launch {
                                when (val r = repository.pushClipboard(code)) {
                                    is AppResult.Success -> onNotify("已写入电脑剪贴板")
                                    is AppResult.Failure -> onNotify(r.message)
                                }
                            }
                        },
                        modifier = Modifier.weight(1f),
                    )
                    SheetActionButton(
                        icon = Icons.Outlined.ContentCopy,
                        label = "复制本机",
                        onClick = {
                            copyToPhoneClipboard(context, code)
                            scannedBarcode = null
                            onNotify("已复制到手机剪贴板")
                        },
                        modifier = Modifier.weight(1f),
                    )
                }
            } else {
                Button(
                    onClick = {
                        scannedBarcode = null
                        scope.launch {
                            when (val r = repository.pushClipboard(code)) {
                                is AppResult.Success -> onNotify("已写入电脑剪贴板")
                                is AppResult.Failure -> onNotify(r.message)
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = sem.inkPrimary,
                        contentColor = MaterialTheme.colorScheme.background,
                    ),
                ) {
                    Text("发送到电脑剪贴板", style = MaterialTheme.typography.labelLarge)
                }
                Spacer(modifier = Modifier.height(10.dp))
                SheetActionButton(
                    icon = Icons.Outlined.ContentCopy,
                    label = "复制本机",
                    onClick = {
                        copyToPhoneClipboard(context, code)
                        scannedBarcode = null
                        onNotify("已复制到手机剪贴板")
                    },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }

    if (showOcrChooser) {
        DaymarkSheetScaffold(
            title = "拍图直连电脑 OCR",
            subtitle = "使用电脑本地 RapidOCR 离线识别文字，不上传云端",
            onDismiss = { showOcrChooser = false },
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Surface(
                    onClick = {
                        showOcrChooser = false
                        launchOcrCamera()
                    },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(16.dp),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    Column(
                        modifier = Modifier.padding(vertical = 20.dp, horizontal = 12.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        IconSquircle(icon = Icons.Outlined.CameraAlt, tint = sem.inkPrimary, size = 44.dp, iconSize = 22.dp)
                        Text("立即拍照", style = MaterialTheme.typography.titleSmall, color = sem.inkPrimary)
                    }
                }
                Surface(
                    onClick = {
                        showOcrChooser = false
                        ocrGalleryPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                    },
                    modifier = Modifier.weight(1f),
                    shape = RoundedCornerShape(16.dp),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    Column(
                        modifier = Modifier.padding(vertical = 20.dp, horizontal = 12.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        IconSquircle(icon = Icons.Outlined.PhotoLibrary, tint = sem.inkPrimary, size = 44.dp, iconSize = 22.dp)
                        Text("相册选图", style = MaterialTheme.typography.titleSmall, color = sem.inkPrimary)
                    }
                }
            }
            Spacer(modifier = Modifier.height(12.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("识别后顺带翻译", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                        Text("自动调用电脑端翻译引擎输出译文", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                    IosSwitch(checked = ocrTranslate, onCheckedChange = { ocrTranslate = it })
                }
            }
        }
    }

    if (ocrLoading) {
        val brush = rememberShimmerBrush()
        DaymarkSheetScaffold(
            title = "",
            onDismiss = {},
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(20.dp),
                        strokeWidth = 2.2.dp,
                        color = sem.inkPrimary,
                    )
                    Spacer(modifier = Modifier.width(12.dp))
                    Column {
                        Text("电脑正在识别文字…", style = MaterialTheme.typography.titleMedium, color = sem.inkPrimary)
                        Text("本地离线引擎处理中，请稍候", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                }
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .padding(14.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.92f))
                    ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.76f))
                    ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.54f))
                }
            }
        }
    }

    ocrResult?.let { r ->
        val display = r.translated.ifBlank { r.text }
        DaymarkSheetScaffold(
            title = "识别结果",
            subtitle = if (display.isNotBlank()) "共 ${display.length} 字 · 可长按选择复制" else "未检测到清晰文字",
            onDismiss = { ocrResult = null },
        ) {
            SelectionContainer {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .padding(14.dp)
                        .verticalScroll(rememberScrollState()),
                ) {
                    Text(
                        text = display.ifBlank { "未识别到明显文字，可尝试拉近距离或改善光线后重新拍摄。" },
                        style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp),
                        color = if (display.isNotBlank()) sem.inkPrimary else sem.inkSecondary,
                    )
                }
            }
            if (display.isNotBlank()) {
                Spacer(modifier = Modifier.height(16.dp))
                Button(
                    onClick = {
                        ocrResult = null
                        scope.launch {
                            when (val res = repository.pushClipboard(display)) {
                                is AppResult.Success -> onNotify("已写入电脑剪贴板")
                                is AppResult.Failure -> onNotify(res.message)
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = sem.inkPrimary,
                        contentColor = MaterialTheme.colorScheme.background,
                    ),
                ) {
                    Text("发送到电脑剪贴板", style = MaterialTheme.typography.labelLarge)
                }
                Spacer(modifier = Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    SheetActionButton(
                        icon = Icons.Outlined.Inbox,
                        label = "存收件箱",
                        onClick = {
                            ocrResult = null
                            scope.launch {
                                when (val res = repository.createInbox("手机拍照识字", display)) {
                                    is AppResult.Success -> onNotify(res.data)
                                    is AppResult.Failure -> onNotify(res.message)
                                }
                            }
                        },
                        modifier = Modifier.weight(1f),
                    )
                    SheetActionButton(
                        icon = Icons.Outlined.ContentCopy,
                        label = "复制本机",
                        onClick = {
                            copyToPhoneClipboard(context, display)
                            ocrResult = null
                            onNotify("已复制到手机剪贴板")
                        },
                        modifier = Modifier.weight(1f),
                    )
                }
            }
        }
    }
}

@Composable
private fun QuickDockItem(
    icon: ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    Column(
        modifier = modifier
            .clip(RoundedCornerShape(12.dp))
            .clickable {
                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                onClick()
            }
            .padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        IconSquircle(
            icon = icon,
            tint = sem.inkPrimary,
            containerColor = sem.iconWell,
            size = 44.dp,
            iconSize = 21.dp,
            cornerRadius = 12.dp,
        )
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium,
            color = sem.inkPrimary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun TransferRowContent(
    task: TransferTask,
    onCancel: () -> Unit,
    onOpen: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(7.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            val dir = if (task.direction == TransferDirection.UPLOAD) "发往电脑" else "下载中"
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = task.name,
                    style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                val meta = when (task.status) {
                    TransferStatus.RUNNING -> "$dir · ${Formatters.size(task.transferredBytes)} / ${Formatters.size(task.totalBytes)} · ${Formatters.speed(task.speedBytesPerSec)}"
                    TransferStatus.QUEUED -> "$dir · 等待中"
                    TransferStatus.DONE -> "已完成 · ${Formatters.size(task.totalBytes)}"
                    TransferStatus.CANCELLED -> "已取消"
                    TransferStatus.FAILED -> task.error
                }
                Text(
                    text = meta,
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = when (task.status) {
                        TransferStatus.DONE -> sem.onlineGreen
                        TransferStatus.FAILED -> sem.offlineRed
                        else -> sem.inkSecondary
                    },
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            when (task.status) {
                TransferStatus.RUNNING, TransferStatus.QUEUED -> {
                    IconButton(onClick = onCancel, modifier = Modifier.size(44.dp)) {
                        Icon(Icons.Rounded.Close, contentDescription = "取消", tint = sem.inkSecondary, modifier = Modifier.size(18.dp))
                    }
                }
                TransferStatus.DONE -> {
                    if (task.direction == TransferDirection.DOWNLOAD) {
                        TextButton(onClick = onOpen) { Text("打开", color = sem.linkBlue) }
                    }
                }
                else -> Unit
            }
        }
        if (task.status == TransferStatus.RUNNING || task.status == TransferStatus.QUEUED) {
            LinearProgressIndicator(
                progress = { task.progress },
                color = sem.inkPrimary,
                trackColor = sem.pillTrack,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(3.dp)
                    .clip(CircleShape),
            )
        }
    }
}

private fun copyToPhoneClipboard(context: Context, text: String) {
    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    cm.setPrimaryClip(ClipData.newPlainText("daymark", text))
}

private suspend fun encodeImageUriToBase64(context: Context, uri: Uri): String? =
    withContext(Dispatchers.IO) {
        runCatching {
            val rawBytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return@runCatching null
            val bmp = BitmapFactory.decodeByteArray(rawBytes, 0, rawBytes.size) ?: return@runCatching null
            val maxEdge = maxOf(bmp.width, bmp.height)
            val scaled = if (maxEdge > 2048) {
                val ratio = 2048f / maxEdge
                Bitmap.createScaledBitmap(bmp, (bmp.width * ratio).toInt(), (bmp.height * ratio).toInt(), true)
            } else {
                bmp
            }
            val out = ByteArrayOutputStream()
            scaled.compress(Bitmap.CompressFormat.JPEG, 88, out)
            if (scaled !== bmp) scaled.recycle()
            bmp.recycle()
            Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
        }.getOrNull()
    }
