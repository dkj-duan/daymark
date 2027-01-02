package com.daymark.companion.ui.remote

import android.graphics.BitmapFactory
import android.util.Base64
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.KeyboardReturn
import androidx.compose.material.icons.automirrored.rounded.VolumeDown
import androidx.compose.material.icons.automirrored.rounded.VolumeOff
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material.icons.outlined.Bedtime
import androidx.compose.material.icons.outlined.Cancel
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.Fullscreen
import androidx.compose.material.icons.outlined.FullscreenExit
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Monitor
import androidx.compose.material.icons.outlined.PowerSettingsNew
import androidx.compose.material.icons.outlined.ScreenshotMonitor
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.SpaceBar
import androidx.compose.material.icons.outlined.SwapHoriz
import androidx.compose.material.icons.outlined.Timer
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.VerticalDivider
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
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.PcSysInfo
import com.daymark.companion.domain.model.RemoteAction
import com.daymark.companion.domain.model.ScreenPreview
import com.daymark.companion.ui.components.DaymarkConfirmSheet
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.PressablePillButton
import com.daymark.companion.ui.components.RemoteFullPageSkeleton
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * 独立二级「< 电脑遥控」工作台（从底部「更多」弹层进入）：
 * - 实时主机状态与前台窗口、按需低清桌面预览（支持全屏放大与刷新）；
 * - 媒体与音量控制、8 键演示/看片快捷键、电源管理（锁屏/关屏/睡眠/定时关机）；
 * - 离线也始终可用的「局域网远程开机 (WOL)」，自动读取电脑有线网卡 MAC；
 * - 支持下拉刷新与带 360° 动效的刷新按钮。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RemoteScreen(
    repository: CompanionRepository,
    onBack: () -> Unit,
    onOpenSettings: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    val sem = LocalDaymarkSemantics.current

    val conn by repository.connection.collectAsState()
    val pcs by repository.store.pcs.collectAsState()
    val activePcId by repository.store.activePcId.collectAsState()
    val activePc = pcs.firstOrNull { it.pcId == activePcId } ?: pcs.firstOrNull()
    val remoteEnabled = conn.permissions.remote
    val wolMac = activePc?.wolMac.orEmpty()

    var sysInfo by remember { mutableStateOf(repository.getCachedSysInfo()) }
    var refreshing by remember { mutableStateOf(false) }

    var preview by remember { mutableStateOf<ScreenPreview?>(null) }
    var previewBitmap by remember { mutableStateOf<ImageBitmap?>(null) }
    var previewLoading by remember { mutableStateOf(false) }
    var showFullPreview by remember { mutableStateOf(false) }

    var confirmAction by remember { mutableStateOf<RemoteAction?>(null) }
    var confirmWol by remember { mutableStateOf(false) }
    var showShutdownSheet by remember { mutableStateOf(false) }

    fun refreshAll(manual: Boolean = false) {
        scope.launch {
            refreshing = true
            val st = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val status = repository.refreshStatus()
                if (status.online && status.permissions.remote) {
                    (repository.fetchSysInfo() as? AppResult.Success)?.let { sysInfo = it.data }
                }
                minShimmer?.await()
                status
            }
            refreshing = false
            if (manual) {
                onNotify(if (st.online) "电脑状态已刷新" else "电脑当前离线，可使用下方远程开机")
            }
        }
    }

    fun fetchScreen() {
        if (previewLoading) return
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        if (!conn.online) {
            onNotify("电脑当前离线，无法获取画面")
            return
        }
        if (!remoteEnabled) {
            onNotify("请先在电脑端「App 永久配对」开启允许电脑遥控")
            return
        }
        scope.launch {
            previewLoading = true
            when (val r = repository.fetchScreenPreview(maxWidth = 960)) {
                is AppResult.Success -> {
                    val bmp = withContext(Dispatchers.Default) {
                        runCatching {
                            val bytes = Base64.decode(r.data.imageB64, Base64.DEFAULT)
                            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                        }.getOrNull()
                    }
                    if (bmp != null) {
                        preview = r.data
                        previewBitmap = bmp
                    } else {
                        onNotify("画面解码失败")
                    }
                }
                is AppResult.Failure -> onNotify(r.message)
            }
            previewLoading = false
        }
    }

    fun runAction(action: RemoteAction, minutes: Int? = null) {
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        if (!conn.online) {
            onNotify("电脑当前离线，可先点击「远程开机」唤醒")
            return
        }
        if (!remoteEnabled) {
            onNotify("请先在电脑端「App 永久配对」开启允许电脑遥控")
            return
        }
        scope.launch {
            when (val r = repository.executeRemote(action, minutes = minutes)) {
                is AppResult.Success -> {
                    onNotify(r.data)
                    if (action == RemoteAction.SHOW_DESKTOP || action == RemoteAction.SWITCH_WINDOW) {
                        (repository.fetchSysInfo() as? AppResult.Success)?.let { sysInfo = it.data }
                    }
                }
                is AppResult.Failure -> onNotify(r.message)
            }
        }
    }

    LaunchedEffect(activePcId) {
        val cached = repository.getCachedSysInfo()
        if (cached != null) {
            sysInfo = cached
        } else {
            refreshAll(manual = false)
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 二级页面顶栏：< 电脑遥控 + 动效刷新 + 设置齿轮
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .height(54.dp)
                .padding(horizontal = 6.dp),
        ) {
            IconButton(
                onClick = onBack,
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .size(48.dp),
            ) {
                Icon(
                    Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(22.dp),
                )
            }
            Column(
                modifier = Modifier.align(Alignment.Center),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    text = "电脑遥控",
                    style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
                    color = sem.inkPrimary,
                )
                Text(
                    text = buildString {
                        append(activePc?.pcName ?: "未配对")
                        if (conn.online) {
                            conn.latencyMs?.let { append(" · ${it}ms") }
                        } else {
                            append(" · 离线")
                        }
                    },
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = if (conn.online) sem.onlineGreen else sem.inkTertiary,
                )
            }
            IconButton(
                onClick = onOpenSettings,
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .size(48.dp),
            ) {
                Icon(
                    Icons.Outlined.Settings,
                    contentDescription = "设置",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(22.dp),
                )
            }
        }

        DaymarkPullRefresh(
            isRefreshing = refreshing,
            onRefresh = { refreshAll(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = refreshing,
                skeleton = { RemoteFullPageSkeleton() },
                content = {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(top = 4.dp, bottom = 28.dp),
            ) {
                if (conn.online && !remoteEnabled) {
                    item {
                        Surface(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 16.dp, vertical = 6.dp),
                            shape = RoundedCornerShape(14.dp),
                            color = sem.warnAmberSoft,
                        ) {
                            Text(
                                text = "请在电脑端「手机传文件 → App 永久配对」为本机开启「允许遥控」权限。",
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.warnAmber,
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp),
                            )
                        }
                    }
                }

                // ---- 1. 电脑实时状态 & 远看画面 ----
                item {
                    MinimalSectionTitle(title = "电脑画面与状态")
                    GroupedListCard {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(16.dp),
                            verticalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                StatusDot(color = if (conn.online) sem.onlineGreen else sem.inkTertiary)
                                Spacer(modifier = Modifier.width(10.dp))
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = sysInfo?.activeWindow?.takeIf { it.isNotBlank() }
                                            ?: activePc?.pcName
                                            ?: "未连接电脑",
                                        style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                                        color = sem.inkPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    val metricText = buildSysMetrics(sysInfo)
                                    Text(
                                        text = metricText.ifBlank {
                                            if (conn.online) "点击下方可随时查看当前桌面缩略图" else "电脑已离线，可使用下方「远程开机」唤醒"
                                        },
                                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                        color = sem.inkSecondary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }

                            if (previewBitmap != null) {
                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .aspectRatio(16f / 9f)
                                        .clip(RoundedCornerShape(12.dp))
                                        .background(sem.iconWell)
                                        .clickable { showFullPreview = true },
                                ) {
                                    Image(
                                        bitmap = previewBitmap!!,
                                        contentDescription = "电脑桌面画面",
                                        contentScale = ContentScale.Crop,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                    if (previewLoading) {
                                        Box(
                                            modifier = Modifier
                                                .fillMaxSize()
                                                .background(sem.inkPrimary.copy(alpha = 0.25f)),
                                            contentAlignment = Alignment.Center,
                                        ) {
                                            CircularProgressIndicator(
                                                modifier = Modifier.size(24.dp),
                                                strokeWidth = 2.2.dp,
                                                color = MaterialTheme.colorScheme.background,
                                            )
                                        }
                                    }
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                ) {
                                    Surface(
                                        onClick = { fetchScreen() },
                                        modifier = Modifier
                                            .weight(1f)
                                            .height(40.dp),
                                        shape = RoundedCornerShape(11.dp),
                                        color = sem.iconWell,
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.Center,
                                        ) {
                                            Icon(Icons.Rounded.Refresh, contentDescription = null, tint = sem.inkPrimary, modifier = Modifier.size(16.dp))
                                            Spacer(modifier = Modifier.width(6.dp))
                                            Text("刷新画面", style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
                                        }
                                    }
                                    Surface(
                                        onClick = {
                                            preview = null
                                            previewBitmap = null
                                        },
                                        modifier = Modifier.height(40.dp),
                                        shape = RoundedCornerShape(11.dp),
                                        color = sem.iconWell,
                                    ) {
                                        Box(modifier = Modifier.padding(horizontal = 16.dp), contentAlignment = Alignment.Center) {
                                            Text("收起", style = MaterialTheme.typography.labelLarge, color = sem.inkSecondary)
                                        }
                                    }
                                }
                            } else {
                                PressablePillButton(
                                    onClick = { fetchScreen() },
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(44.dp),
                                    shape = RoundedCornerShape(12.dp),
                                    containerColor = sem.iconWell,
                                    border = null,
                                ) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.Center,
                                    ) {
                                        if (previewLoading) {
                                            CircularProgressIndicator(
                                                modifier = Modifier.size(16.dp),
                                                strokeWidth = 1.8.dp,
                                                color = sem.inkPrimary,
                                            )
                                            Spacer(modifier = Modifier.width(8.dp))
                                            Text("正在获取电脑画面…", style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
                                        } else {
                                            Icon(Icons.Outlined.ScreenshotMonitor, contentDescription = null, tint = sem.inkPrimary, modifier = Modifier.size(18.dp))
                                            Spacer(modifier = Modifier.width(7.dp))
                                            Text("看一眼电脑画面", style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // ---- 2. 媒体与音量控制台 ----
                item {
                    MinimalSectionTitle(title = "媒体与音量")
                    GroupedListCard {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .graphicsLayer { alpha = if (conn.online && remoteEnabled) 1f else 0.52f }
                                .padding(horizontal = 18.dp, vertical = 18.dp),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.spacedBy(16.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(26.dp),
                            ) {
                                PressablePillButton(
                                    onClick = { runAction(RemoteAction.MEDIA_PREV) },
                                    modifier = Modifier.size(50.dp),
                                    containerColor = sem.iconWell,
                                    border = null,
                                ) {
                                    Icon(Icons.Rounded.SkipPrevious, contentDescription = "上一曲", tint = sem.inkPrimary, modifier = Modifier.size(25.dp))
                                }
                                PressablePillButton(
                                    onClick = { runAction(RemoteAction.MEDIA_PLAY_PAUSE) },
                                    modifier = Modifier.size(66.dp),
                                    containerColor = sem.inkPrimary,
                                    border = null,
                                ) {
                                    Icon(
                                        Icons.Rounded.PlayArrow,
                                        contentDescription = "播放/暂停",
                                        tint = MaterialTheme.colorScheme.background,
                                        modifier = Modifier.size(32.dp),
                                    )
                                }
                                PressablePillButton(
                                    onClick = { runAction(RemoteAction.MEDIA_NEXT) },
                                    modifier = Modifier.size(50.dp),
                                    containerColor = sem.iconWell,
                                    border = null,
                                ) {
                                    Icon(Icons.Rounded.SkipNext, contentDescription = "下一曲", tint = sem.inkPrimary, modifier = Modifier.size(25.dp))
                                }
                            }

                            Surface(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(46.dp),
                                shape = CircleShape,
                                color = sem.iconWell,
                            ) {
                                Row(modifier = Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
                                    Box(
                                        modifier = Modifier
                                            .weight(1f)
                                            .fillMaxSize()
                                            .clickable { runAction(RemoteAction.VOL_DOWN) },
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Icon(Icons.AutoMirrored.Rounded.VolumeDown, contentDescription = "音量减", tint = sem.inkPrimary, modifier = Modifier.size(21.dp))
                                    }
                                    VerticalDivider(modifier = Modifier.height(18.dp), thickness = 0.6.dp, color = sem.divider)
                                    Box(
                                        modifier = Modifier
                                            .weight(1f)
                                            .fillMaxSize()
                                            .clickable { runAction(RemoteAction.VOL_MUTE) },
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Icon(Icons.AutoMirrored.Rounded.VolumeOff, contentDescription = "静音", tint = sem.inkPrimary, modifier = Modifier.size(20.dp))
                                    }
                                    VerticalDivider(modifier = Modifier.height(18.dp), thickness = 0.6.dp, color = sem.divider)
                                    Box(
                                        modifier = Modifier
                                            .weight(1f)
                                            .fillMaxSize()
                                            .clickable { runAction(RemoteAction.VOL_UP) },
                                        contentAlignment = Alignment.Center,
                                    ) {
                                        Icon(Icons.AutoMirrored.Rounded.VolumeUp, contentDescription = "音量加", tint = sem.inkPrimary, modifier = Modifier.size(21.dp))
                                    }
                                }
                            }
                        }
                    }
                }

                // ---- 3. 演示与快捷按键（8 键完整矩阵）----
                item {
                    MinimalSectionTitle(title = "演示与快捷按键")
                    GroupedListCard {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .graphicsLayer { alpha = if (conn.online && remoteEnabled) 1f else 0.52f }
                                .padding(12.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                RemoteKeyTile(Icons.AutoMirrored.Rounded.KeyboardArrowLeft, "快退/上页", { runAction(RemoteAction.KEY_LEFT) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.Outlined.SpaceBar, "空格暂停", { runAction(RemoteAction.KEY_SPACE) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.AutoMirrored.Rounded.KeyboardArrowRight, "快进/下页", { runAction(RemoteAction.KEY_RIGHT) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.Outlined.Fullscreen, "切换全屏", { runAction(RemoteAction.KEY_F11) }, Modifier.weight(1f))
                            }
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                RemoteKeyTile(Icons.Outlined.DesktopWindows, "显示桌面", { runAction(RemoteAction.SHOW_DESKTOP) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.Outlined.SwapHoriz, "切换窗口", { runAction(RemoteAction.SWITCH_WINDOW) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.AutoMirrored.Rounded.KeyboardReturn, "回车确认", { runAction(RemoteAction.KEY_ENTER) }, Modifier.weight(1f))
                                RemoteKeyTile(Icons.Outlined.FullscreenExit, "退出全屏", { runAction(RemoteAction.KEY_ESC) }, Modifier.weight(1f))
                            }
                        }
                    }
                }

                // ---- 4. 电源与远程开机 (WOL) ----
                item {
                    MinimalSectionTitle(
                        title = "电源与远程唤醒",
                        trailing = {
                            if (wolMac.isNotBlank()) {
                                Text(
                                    text = wolMac,
                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                    color = sem.inkTertiary,
                                    modifier = Modifier.padding(end = 4.dp),
                                )
                            }
                        },
                    )
                    GroupedListCard {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(14.dp),
                            verticalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            // 远程开机（WOL）始终高亮可用，不受电脑离线或 remote 开关限制
                            PowerActionTile(
                                icon = Icons.Outlined.PowerSettingsNew,
                                label = if (wolMac.isNotBlank()) "局域网远程开机 (WOL)" else "配置网卡 MAC 开启远程开机",
                                containerColor = if (!conn.online && wolMac.isNotBlank()) sem.linkBlueSoft else sem.iconWell,
                                tint = if (!conn.online && wolMac.isNotBlank()) sem.linkBlue else sem.inkPrimary,
                                onClick = {
                                    if (wolMac.isBlank()) {
                                        onNotify("尚未获取有线网卡 MAC，请在「设置 → 主机」中填写或重启电脑端后刷新")
                                        onOpenSettings()
                                    } else {
                                        confirmWol = true
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            )

                            Column(
                                modifier = Modifier.graphicsLayer { alpha = if (conn.online && remoteEnabled) 1f else 0.52f },
                                verticalArrangement = Arrangement.spacedBy(10.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                ) {
                                    PowerActionTile(
                                        icon = Icons.Outlined.Lock,
                                        label = "锁定电脑",
                                        onClick = { confirmAction = RemoteAction.LOCK },
                                        modifier = Modifier.weight(1f),
                                    )
                                    PowerActionTile(
                                        icon = Icons.Outlined.Monitor,
                                        label = "关闭屏幕",
                                        onClick = { confirmAction = RemoteAction.SCREEN_OFF },
                                        modifier = Modifier.weight(1f),
                                    )
                                }
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                                ) {
                                    PowerActionTile(
                                        icon = Icons.Outlined.Bedtime,
                                        label = "电脑睡眠",
                                        onClick = { confirmAction = RemoteAction.SLEEP },
                                        modifier = Modifier.weight(1f),
                                    )
                                    PowerActionTile(
                                        icon = Icons.Outlined.Timer,
                                        label = "定时关机",
                                        onClick = {
                                            if (!conn.online) {
                                                onNotify("电脑当前离线")
                                            } else if (!remoteEnabled) {
                                                onNotify("请先在电脑端「App 永久配对」开启允许电脑遥控")
                                            } else {
                                                showShutdownSheet = true
                                            }
                                        },
                                        modifier = Modifier.weight(1f),
                                    )
                                }
                                PowerActionTile(
                                    icon = Icons.Outlined.PowerSettingsNew,
                                    label = "立刻关机",
                                    containerColor = sem.offlineRedSoft,
                                    tint = sem.offlineRed,
                                    onClick = {
                                        if (!conn.online) {
                                            onNotify("电脑当前离线")
                                        } else if (!remoteEnabled) {
                                            onNotify("请先在电脑端「App 永久配对」开启允许电脑遥控")
                                        } else {
                                            confirmAction = RemoteAction.SHUTDOWN_NOW
                                        }
                                    },
                                    modifier = Modifier.fillMaxWidth(),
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

    // ---- 远程开机确认弹层 ----
    if (confirmWol && activePc != null) {
        DaymarkConfirmSheet(
            icon = Icons.Outlined.PowerSettingsNew,
            title = "远程唤醒「${activePc.pcName}」？",
            message = "将向局域网广播 Wake-on-LAN 魔术包（MAC: $wolMac）。前提：电脑已插网线，且已在 BIOS 和 Windows 网卡设置中开启网络唤醒。",
            confirmLabel = "立即唤醒电脑",
            onConfirm = {
                confirmWol = false
                scope.launch {
                    when (val r = repository.sendWakeOnLan(activePc)) {
                        is AppResult.Success -> onNotify(r.data)
                        is AppResult.Failure -> onNotify(r.message)
                    }
                }
            },
            onDismiss = { confirmWol = false },
        )
    }

    // ---- 锁屏 / 关屏 / 睡眠 / 立刻关机二次确认 ----
    confirmAction?.let { act ->
        val (icon, title, desc, btn) = when (act) {
            RemoteAction.LOCK -> Quad(
                Icons.Outlined.Lock,
                "立即锁定电脑？",
                "电脑将立即返回系统锁屏界面，不影响后台任务与文件传输。",
                "锁定电脑",
            )
            RemoteAction.SCREEN_OFF -> Quad(
                Icons.Outlined.Monitor,
                "关闭电脑显示器？",
                "仅关闭显示器背光以省电，移动鼠标或按任意键即可唤醒。",
                "关闭屏幕",
            )
            RemoteAction.SHUTDOWN_NOW -> Quad(
                Icons.Outlined.PowerSettingsNew,
                "确认立刻关闭电脑？",
                "电脑将在 2 秒后直接关机，未保存的文档与后台任务可能会丢失，请确认已保存工作。",
                "确认立刻关机",
            )
            else -> Quad(
                Icons.Outlined.Bedtime,
                "让电脑进入睡眠？",
                "睡眠期间将断开与手机的连接，可通过「远程开机」或到电脑旁唤醒。",
                "进入睡眠",
            )
        }
        DaymarkConfirmSheet(
            icon = icon,
            title = title,
            message = desc,
            confirmLabel = btn,
            destructive = act == RemoteAction.SLEEP || act == RemoteAction.SHUTDOWN_NOW,
            onConfirm = {
                confirmAction = null
                runAction(act)
            },
            onDismiss = { confirmAction = null },
        )
    }

    // ---- 定时关机选择弹层 ----
    if (showShutdownSheet) {
        TimedShutdownSheet(
            onDismiss = { showShutdownSheet = false },
            onSchedule = { mins ->
                showShutdownSheet = false
                runAction(RemoteAction.SHUTDOWN_DELAY, minutes = mins)
            },
            onCancelSchedule = {
                showShutdownSheet = false
                runAction(RemoteAction.SHUTDOWN_CANCEL)
            },
        )
    }

    // ---- 全屏桌面画面预览弹层 ----
    if (showFullPreview && previewBitmap != null) {
        DaymarkSheetScaffold(
            title = "电脑桌面预览",
            subtitle = preview?.let { "${it.width}×${it.height} · 点击下方按钮可刷新" },
            onDismiss = { showFullPreview = false },
        ) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(16f / 9f)
                    .clip(RoundedCornerShape(14.dp))
                    .background(sem.iconWell),
            ) {
                Image(
                    bitmap = previewBitmap!!,
                    contentDescription = "电脑桌面画面",
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize(),
                )
            }
            Spacer(modifier = Modifier.height(14.dp))
            Button(
                onClick = { fetchScreen() },
                enabled = !previewLoading,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                shape = RoundedCornerShape(13.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = sem.inkPrimary,
                    contentColor = MaterialTheme.colorScheme.background,
                ),
            ) {
                Icon(Icons.Rounded.Refresh, contentDescription = null, modifier = Modifier.size(18.dp))
                Spacer(modifier = Modifier.width(6.dp))
                Text(if (previewLoading) "正在刷新…" else "刷新当前画面", style = MaterialTheme.typography.labelLarge)
            }
        }
    }
}

private data class Quad(
    val icon: ImageVector,
    val title: String,
    val desc: String,
    val btn: String,
)

@Composable
private fun RemoteKeyTile(
    icon: ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    PressablePillButton(
        onClick = onClick,
        modifier = modifier.height(62.dp),
        shape = RoundedCornerShape(12.dp),
        containerColor = sem.iconWell,
        border = null,
    ) {
        Column(
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Icon(icon, contentDescription = null, tint = sem.inkPrimary, modifier = Modifier.size(19.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

@Composable
private fun PowerActionTile(
    icon: ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    containerColor: Color = LocalDaymarkSemantics.current.iconWell,
    tint: Color = LocalDaymarkSemantics.current.inkPrimary,
) {
    PressablePillButton(
        onClick = onClick,
        modifier = modifier.height(46.dp),
        shape = RoundedCornerShape(12.dp),
        containerColor = containerColor,
        border = null,
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center,
            modifier = Modifier.padding(horizontal = 10.dp),
        ) {
            Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(18.dp))
            Spacer(modifier = Modifier.width(6.dp))
            Text(label, style = MaterialTheme.typography.labelLarge, color = tint, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun TimedShutdownSheet(
    onDismiss: () -> Unit,
    onSchedule: (Int) -> Unit,
    onCancelSchedule: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val presets = listOf(15 to "15 分钟后", 30 to "30 分钟后", 60 to "1 小时后", 120 to "2 小时后")

    DaymarkSheetScaffold(
        title = "定时关机",
        subtitle = "适合睡前听歌、看视频或等待下载完成后自动关机",
        onDismiss = onDismiss,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                presets.forEachIndexed { idx, (mins, label) ->
                    if (idx > 0) HairlineDivider()
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { onSchedule(mins) }
                            .padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Icon(Icons.Outlined.PowerSettingsNew, contentDescription = null, tint = sem.inkPrimary, modifier = Modifier.size(19.dp))
                        Spacer(modifier = Modifier.width(12.dp))
                        Text(label, style = MaterialTheme.typography.bodyLarge, color = sem.inkPrimary, modifier = Modifier.weight(1f))
                        Text("设置", style = MaterialTheme.typography.labelMedium, color = sem.linkBlue)
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(12.dp))
        Surface(
            onClick = onCancelSchedule,
            modifier = Modifier
                .fillMaxWidth()
                .height(46.dp),
            shape = RoundedCornerShape(13.dp),
            color = sem.offlineRedSoft,
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
                Icon(Icons.Outlined.Cancel, contentDescription = null, tint = sem.offlineRed, modifier = Modifier.size(18.dp))
                Spacer(modifier = Modifier.width(6.dp))
                Text("取消已设置的定时关机", style = MaterialTheme.typography.labelLarge, color = sem.offlineRed)
            }
        }
    }
}

private fun buildSysMetrics(info: PcSysInfo?): String {
    if (info == null) return ""
    val parts = mutableListOf<String>()
    info.cpuPercent?.let { parts.add("CPU $it%") }
    info.memPercent?.let { parts.add("内存 $it%") }
    info.diskFreeGb?.let { parts.add("系统盘剩 ${it.toInt()}GB") }
    info.uptimeSec?.let { sec ->
        val hrs = sec / 3600L
        val mins = (sec % 3600L) / 60L
        parts.add(if (hrs > 0) "运行 ${hrs}h${mins}m" else "运行 ${mins}m")
    }
    return parts.joinToString(" · ")
}
