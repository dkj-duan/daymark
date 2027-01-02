package com.daymark.companion.ui.settings

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.outlined.Build
import androidx.compose.material.icons.outlined.CloudSync
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.DesktopWindows
import androidx.compose.material.icons.outlined.Edit
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Notifications
import androidx.compose.material.icons.outlined.Palette
import androidx.compose.material.icons.outlined.Screenshot
import androidx.compose.material.icons.outlined.Sync
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.daymark.companion.BuildConfig
import com.daymark.companion.R
import com.daymark.companion.data.local.OfflineOpEntity
import com.daymark.companion.data.remote.WolSender
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppThemeMode
import com.daymark.companion.domain.model.ConnectionSnapshot
import com.daymark.companion.domain.model.PairedPc
import com.daymark.companion.ui.components.DaymarkConfirmSheet
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IosSwitch
import com.daymark.companion.ui.components.SettingsCheckRow
import com.daymark.companion.ui.components.SettingsListRow
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.worker.ScreenshotObserver
import com.daymark.companion.worker.TransferService
import kotlinx.coroutines.launch

/**
 * 独立二级「设置」页面（对标 iOS / Orca `< 设置` 极简布局）：
 * - 从「互传」或「更多」右上角齿轮进入，支持系统返回键退出；
 * - 收紧为 3 张纯净白卡（主机 / 外观・通知・同步与离线 / 故障排查・关于），所有细项由统一底部弹层承接。
 */
@Composable
fun SettingsScreen(
    repository: CompanionRepository,
    screenshotObserver: ScreenshotObserver,
    onBack: () -> Unit,
    onAddPc: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current

    val conn by repository.connection.collectAsState()
    val pcs by repository.store.pcs.collectAsState()
    val activePcId by repository.store.activePcId.collectAsState()
    val autoScreenshot by repository.store.autoSyncScreenshots.collectAsState()
    val themeMode by repository.store.themeMode.collectAsState()
    val dynamicColor by repository.store.useDynamicColor.collectAsState()
    val notifyTransfer by repository.store.notifyOnTransferDone.collectAsState()
    val notifySync by repository.store.notifyOnSyncDone.collectAsState()
    val notifyAlerts by repository.store.notifyOnAlerts.collectAsState()
    val offlineOps by repository.offlineOps.collectAsState(initial = emptyList())

    var notifEnabled by remember { mutableStateOf(TransferService.areNotificationsEnabled(context)) }

    DisposableEffect(lifecycleOwner) {
        val obs = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                notifEnabled = TransferService.areNotificationsEnabled(context)
            }
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }

    var showHostSheet by remember { mutableStateOf(false) }
    var editingRemoteUrlPc by remember { mutableStateOf<PairedPc?>(null) }
    var confirmRemovePc by remember { mutableStateOf<PairedPc?>(null) }
    var showAppearanceSheet by remember { mutableStateOf(false) }
    var showNotifSheet by remember { mutableStateOf(false) }
    var showSyncSheet by remember { mutableStateOf(false) }
    var showScreenshotPermExplain by remember { mutableStateOf(false) }
    var confirmClearQueue by remember { mutableStateOf(false) }
    var showDiagSheet by remember { mutableStateOf(false) }
    var showAboutSheet by remember { mutableStateOf(false) }

    val mediaPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            repository.store.setAutoSyncScreenshots(true)
            screenshotObserver.start()
            onNotify("已开启新截图自动同步")
        } else {
            onNotify("需要相册读取权限才能监听新截图")
        }
    }

    val notifPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        notifEnabled = TransferService.areNotificationsEnabled(context) || granted
        if (granted) {
            onNotify("已开启系统通知提醒")
        } else {
            onNotify("系统通知未授权，可在设置中随时打开")
        }
    }

    val activePc = pcs.firstOrNull { it.pcId == activePcId } ?: pcs.firstOrNull()
    val themeShort = when (themeMode) {
        AppThemeMode.SYSTEM -> "系统"
        AppThemeMode.LIGHT -> "浅色"
        AppThemeMode.DARK -> "深色"
    }
    val hostValue = when {
        activePc == null -> "未配对"
        conn.online && conn.latencyMs != null -> "${conn.latencyMs}ms · 在线"
        conn.online -> "在线"
        else -> "离线"
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 极简居中顶栏：< 设置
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
            Text(
                text = "设置",
                style = MaterialTheme.typography.titleLarge.copy(fontWeight = FontWeight.SemiBold),
                color = sem.inkPrimary,
                modifier = Modifier.align(Alignment.Center),
            )
        }

        LazyColumn(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            contentPadding = PaddingValues(top = 8.dp, bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Card 1: 主机
            item {
                GroupedListCard(cornerRadius = 20.dp) {
                    SettingsListRow(
                        icon = Icons.Outlined.DesktopWindows,
                        title = activePc?.pcName ?: "主机",
                        value = hostValue,
                        valueColor = if (conn.online) sem.onlineGreen else sem.inkTertiary,
                        leadingDotColor = if (activePc != null) {
                            if (conn.online) sem.onlineGreen else sem.inkTertiary
                        } else null,
                        onClick = { showHostSheet = true },
                    )
                }
            }

            // Card 2: 外观、通知、同步与离线
            item {
                GroupedListCard(cornerRadius = 20.dp) {
                    SettingsListRow(
                        icon = Icons.Outlined.Palette,
                        title = "外观",
                        value = themeShort,
                        onClick = { showAppearanceSheet = true },
                    )
                    HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                    SettingsListRow(
                        icon = Icons.Outlined.Notifications,
                        title = "通知",
                        value = if (notifEnabled) "已开启" else "未授权",
                        valueColor = if (notifEnabled) sem.inkTertiary else sem.warnAmber,
                        onClick = { showNotifSheet = true },
                    )
                    HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                    SettingsListRow(
                        icon = Icons.Outlined.Sync,
                        title = "同步与离线",
                        value = when {
                            offlineOps.isNotEmpty() -> "待传 ${offlineOps.size}"
                            autoScreenshot -> "截图同步中"
                            else -> "已同步"
                        },
                        valueColor = if (offlineOps.isNotEmpty()) sem.linkBlue else sem.inkTertiary,
                        onClick = { showSyncSheet = true },
                    )
                }
            }

            // Card 3: 故障排查、关于
            item {
                GroupedListCard(cornerRadius = 20.dp) {
                    SettingsListRow(
                        icon = Icons.Outlined.Build,
                        title = "故障排查",
                        onClick = { showDiagSheet = true },
                    )
                    HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                    SettingsListRow(
                        icon = Icons.Outlined.Info,
                        title = "关于日迹伴侣",
                        value = "v${BuildConfig.VERSION_NAME}",
                        onClick = { showAboutSheet = true },
                    )
                }
            }
        }
    }

    // ---- 主机管理弹层 ----
    if (showHostSheet) {
        HostManageSheet(
            pcs = pcs,
            activePcId = activePcId,
            conn = conn,
            onDismiss = { showHostSheet = false },
            onSelect = { pc ->
                repository.store.setActivePc(pc.pcId)
                scope.launch { repository.refreshStatus() }
                onNotify("已切换到 ${pc.pcName}")
            },
            onEditRemote = { pc ->
                showHostSheet = false
                editingRemoteUrlPc = pc
            },
            onRequestRemove = { pc ->
                showHostSheet = false
                confirmRemovePc = pc
            },
            onAddPc = {
                showHostSheet = false
                onAddPc()
            },
        )
    }

    editingRemoteUrlPc?.let { pc ->
        RemoteUrlSheet(
            pc = pc,
            onDismiss = { editingRemoteUrlPc = null },
            onSave = { url, mac ->
                repository.store.updateRemoteBaseUrl(pc.pcId, url)
                repository.store.updateWolMac(pc.pcId, mac)
                editingRemoteUrlPc = null
                onNotify("主机连接与唤醒配置已保存")
            },
        )
    }

    confirmRemovePc?.let { pc ->
        DaymarkConfirmSheet(
            icon = Icons.Outlined.Delete,
            title = "移除「${pc.pcName}」？",
            message = "移除后需要重新扫码或输入配对码才能连接此电脑。电脑上的数据不会被删除。",
            confirmLabel = "确认移除",
            destructive = true,
            onConfirm = {
                confirmRemovePc = null
                repository.store.removePc(pc.pcId)
                onNotify("已移除 ${pc.pcName}")
            },
            onDismiss = { confirmRemovePc = null },
        )
    }

    if (showAppearanceSheet) {
        AppearanceSheet(
            themeMode = themeMode,
            dynamicColor = dynamicColor,
            onSelectMode = { mode ->
                repository.store.setThemeMode(mode)
                onNotify("已切换为${mode.label}主题")
            },
            onToggleDynamic = { repository.store.setUseDynamicColor(it) },
            onDismiss = { showAppearanceSheet = false },
        )
    }

    if (showNotifSheet) {
        NotificationSheet(
            systemEnabled = notifEnabled,
            notifyTransfer = notifyTransfer,
            notifySync = notifySync,
            notifyAlerts = notifyAlerts,
            onRequestPermission = {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    notifPermLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                } else {
                    TransferService.openSystemNotificationSettings(context)
                }
            },
            onOpenSystemSettings = { TransferService.openSystemNotificationSettings(context) },
            onToggleTransfer = { repository.store.setNotifyOnTransferDone(it) },
            onToggleSync = { repository.store.setNotifyOnSyncDone(it) },
            onToggleAlerts = {
                repository.store.setNotifyOnAlerts(it)
                if (it) repository.scheduleAlertMonitor()
            },
            onDismiss = { showNotifSheet = false },
        )
    }

    if (showSyncSheet) {
        SyncSheet(
            autoScreenshot = autoScreenshot,
            offlineOps = offlineOps,
            onToggleScreenshot = { want ->
                if (!want) {
                    repository.store.setAutoSyncScreenshots(false)
                    screenshotObserver.stop()
                    onNotify("已关闭截图自动同步")
                } else {
                    val perm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        Manifest.permission.READ_MEDIA_IMAGES
                    } else {
                        Manifest.permission.READ_EXTERNAL_STORAGE
                    }
                    if (ContextCompat.checkSelfPermission(context, perm) == PackageManager.PERMISSION_GRANTED) {
                        repository.store.setAutoSyncScreenshots(true)
                        screenshotObserver.start()
                        onNotify("已开启新截图自动同步")
                    } else {
                        showSyncSheet = false
                        showScreenshotPermExplain = true
                    }
                }
            },
            onRetryAll = {
                scope.launch {
                    val n = repository.drainOfflineQueue()
                    onNotify(if (n > 0) "已补传 $n 条记录" else "电脑暂不可达，稍后自动重试")
                }
            },
            onRequestClear = {
                showSyncSheet = false
                confirmClearQueue = true
            },
            onDismiss = { showSyncSheet = false },
        )
    }

    if (showScreenshotPermExplain) {
        DaymarkConfirmSheet(
            icon = Icons.Outlined.Screenshot,
            title = "开启新截图自动同步",
            message = "需要相册读取权限，仅用于检测新生成的截图并静默发送至当前电脑剪贴板，不会扫描或上传旧照片。",
            confirmLabel = "继续授权",
            onConfirm = {
                showScreenshotPermExplain = false
                val perm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    Manifest.permission.READ_MEDIA_IMAGES
                } else {
                    Manifest.permission.READ_EXTERNAL_STORAGE
                }
                mediaPermLauncher.launch(perm)
            },
            onDismiss = { showScreenshotPermExplain = false },
        )
    }

    if (confirmClearQueue) {
        DaymarkConfirmSheet(
            icon = Icons.Outlined.Delete,
            title = "清空 ${offlineOps.size} 条待传记录？",
            message = "清空后这些尚未同步到电脑的离线待办、收件箱或日报记录将无法恢复。",
            confirmLabel = "清空队列",
            destructive = true,
            onConfirm = {
                confirmClearQueue = false
                scope.launch {
                    repository.clearOfflineQueue()
                    onNotify("已清空离线待传队列")
                }
            },
            onDismiss = { confirmClearQueue = false },
        )
    }

    if (showDiagSheet) {
        DiagnosticsSheet(
            activePc = activePc,
            conn = conn,
            notifEnabled = notifEnabled,
            onRefresh = {
                scope.launch {
                    repository.refreshStatus()
                    onNotify(if (repository.connection.value.online) "连接正常" else "无法连接电脑，请检查局域网或防火墙")
                }
            },
            onDismiss = { showDiagSheet = false },
        )
    }

    if (showAboutSheet) {
        AboutSheet(
            conn = conn,
            onDismiss = { showAboutSheet = false },
        )
    }
}

@Composable
private fun HostManageSheet(
    pcs: List<PairedPc>,
    activePcId: String,
    conn: ConnectionSnapshot,
    onDismiss: () -> Unit,
    onSelect: (PairedPc) -> Unit,
    onEditRemote: (PairedPc) -> Unit,
    onRequestRemove: (PairedPc) -> Unit,
    onAddPc: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "已配对电脑",
        subtitle = "点击切换默认主机，或配置外出备用远程地址",
        onDismiss = onDismiss,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                pcs.forEachIndexed { idx, pc ->
                    if (idx > 0) HairlineDivider(startIndent = 42.dp)
                    val isCurrent = pc.pcId == activePcId || (activePcId.isBlank() && idx == 0)
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { onSelect(pc) }
                            .padding(start = 16.dp, end = 6.dp, top = 12.dp, bottom = 12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        StatusDot(color = if (isCurrent && conn.online) sem.onlineGreen else sem.inkTertiary)
                        Spacer(modifier = Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(
                                    text = pc.pcName,
                                    style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                                    color = sem.inkPrimary,
                                )
                                if (isCurrent) {
                                    Text(
                                        text = "当前",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = sem.linkBlue,
                                    )
                                }
                            }
                            Text(
                                text = buildString {
                                    append("${pc.lanHost}:${pc.lanPort}")
                                    if (pc.remoteBaseUrl.isNotBlank()) append(" · 远程已配")
                                },
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = sem.inkSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                        IconButton(onClick = { onEditRemote(pc) }, modifier = Modifier.size(44.dp)) {
                            Icon(Icons.Outlined.Edit, contentDescription = "远程地址", tint = sem.inkSecondary, modifier = Modifier.size(18.dp))
                        }
                        IconButton(onClick = { onRequestRemove(pc) }, modifier = Modifier.size(44.dp)) {
                            Icon(Icons.Outlined.Delete, contentDescription = "移除", tint = sem.offlineRed, modifier = Modifier.size(18.dp))
                        }
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(14.dp))
        Button(
            onClick = onAddPc,
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp),
            shape = RoundedCornerShape(13.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = sem.inkPrimary,
                contentColor = MaterialTheme.colorScheme.background,
            ),
        ) {
            Icon(Icons.Rounded.Add, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(modifier = Modifier.width(6.dp))
            Text("配对新电脑", style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun RemoteUrlSheet(
    pc: PairedPc,
    onDismiss: () -> Unit,
    onSave: (remoteUrl: String, wolMac: String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var draft by remember(pc.pcId) { mutableStateOf(pc.remoteBaseUrl) }
    var macDraft by remember(pc.pcId) { mutableStateOf(pc.wolMac) }
    var macErr by remember { mutableStateOf("") }
    val fieldColors = OutlinedTextFieldDefaults.colors(
        unfocusedContainerColor = MaterialTheme.colorScheme.background,
        focusedContainerColor = MaterialTheme.colorScheme.background,
        unfocusedBorderColor = Color.Transparent,
        focusedBorderColor = sem.inkPrimary,
    )

    DaymarkSheetScaffold(
        title = "主机连接与远程唤醒",
        subtitle = "为「${pc.pcName}」配置备用远程地址与有线网卡 MAC",
        onDismiss = onDismiss,
    ) {
        Text(
            text = "备用远程地址（可选，外出时填 Tailscale IP 或 HTTPS 域名）：",
            style = MaterialTheme.typography.bodySmall,
            color = sem.inkSecondary,
        )
        Spacer(modifier = Modifier.height(6.dp))
        OutlinedTextField(
            value = draft,
            onValueChange = { draft = it },
            placeholder = { Text("http://100.64.0.10:18689") },
            singleLine = true,
            shape = RoundedCornerShape(13.dp),
            colors = fieldColors,
            modifier = Modifier.fillMaxWidth(),
        )
        Spacer(modifier = Modifier.height(14.dp))
        Text(
            text = "有线网卡 MAC 地址（用于局域网远程开机 WOL，自动探测或手填）：",
            style = MaterialTheme.typography.bodySmall,
            color = sem.inkSecondary,
        )
        Spacer(modifier = Modifier.height(6.dp))
        OutlinedTextField(
            value = macDraft,
            onValueChange = {
                macDraft = it.uppercase()
                macErr = ""
            },
            placeholder = { Text("AA:BB:CC:DD:EE:FF") },
            singleLine = true,
            shape = RoundedCornerShape(13.dp),
            colors = fieldColors,
            modifier = Modifier.fillMaxWidth(),
        )
        if (macErr.isNotBlank()) {
            Text(
                text = macErr,
                style = MaterialTheme.typography.bodySmall,
                color = sem.offlineRed,
                modifier = Modifier.padding(top = 6.dp),
            )
        }
        Spacer(modifier = Modifier.height(16.dp))
        Button(
            onClick = {
                val rawMac = macDraft.trim()
                val cleanMac = if (rawMac.isEmpty()) "" else WolSender.normalizeMac(rawMac)
                if (rawMac.isNotEmpty() && cleanMac.isEmpty()) {
                    macErr = "MAC 格式有误，请填写如 34:5A:60:E4:00:19"
                    return@Button
                }
                onSave(draft.trim(), cleanMac)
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
            Text("保存配置", style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun AppearanceSheet(
    themeMode: AppThemeMode,
    dynamicColor: Boolean,
    onSelectMode: (AppThemeMode) -> Unit,
    onToggleDynamic: (Boolean) -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "外观",
        onDismiss = onDismiss,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                val desc = mapOf(
                    AppThemeMode.SYSTEM to "自动匹配系统深浅色",
                    AppThemeMode.LIGHT to "温润米白画布，清晰耐看",
                    AppThemeMode.DARK to "深炭护眼画布，夜间不刺眼",
                )
                AppThemeMode.entries.forEachIndexed { idx, mode ->
                    if (idx > 0) HairlineDivider()
                    SettingsCheckRow(
                        title = mode.label,
                        subtitle = desc[mode],
                        selected = mode == themeMode,
                        onClick = { onSelectMode(mode) },
                    )
                }
            }
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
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
                        Text(
                            text = "跟随系统壁纸取色",
                            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                            color = sem.inkPrimary,
                        )
                        Text(
                            text = "使用 Android Material You 动态配色",
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                        )
                    }
                    IosSwitch(checked = dynamicColor, onCheckedChange = onToggleDynamic)
                }
            }
        }
    }
}

@Composable
private fun NotificationSheet(
    systemEnabled: Boolean,
    notifyTransfer: Boolean,
    notifySync: Boolean,
    notifyAlerts: Boolean,
    onRequestPermission: () -> Unit,
    onOpenSystemSettings: () -> Unit,
    onToggleTransfer: (Boolean) -> Unit,
    onToggleSync: (Boolean) -> Unit,
    onToggleAlerts: (Boolean) -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "通知",
        subtitle = "控制传输完成、失败及离线补传提醒",
        onDismiss = onDismiss,
    ) {
        if (!systemEnabled) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = sem.warnAmberSoft,
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "系统通知未开启",
                            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = sem.warnAmber,
                        )
                        Text(
                            text = "开启后可在通知栏查看传输进度与完成提醒",
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                        )
                    }
                    Spacer(modifier = Modifier.width(10.dp))
                    Button(
                        onClick = onRequestPermission,
                        shape = RoundedCornerShape(10.dp),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = sem.inkPrimary,
                            contentColor = MaterialTheme.colorScheme.background,
                        ),
                    ) {
                        Text("去开启", style = MaterialTheme.typography.labelMedium)
                    }
                }
            }
            Spacer(modifier = Modifier.height(12.dp))
        }

        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("文件传输完成与失败提醒", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                        Text("点击下载完成通知可直接打开文件", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                    IosSwitch(checked = notifyTransfer, onCheckedChange = onToggleTransfer)
                }
                HairlineDivider()
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("离线记录补传汇总", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                        Text("恢复连接后静默提示已同步条数", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                    IosSwitch(checked = notifySync, onCheckedChange = onToggleSync)
                }
                HairlineDivider()
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("站点故障与任务告警", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                        Text("站点离线、证书临期或后台媒体任务失败时提醒", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                    IosSwitch(checked = notifyAlerts, onCheckedChange = onToggleAlerts)
                }
            }
        }

        Spacer(modifier = Modifier.height(12.dp))
        Surface(
            onClick = onOpenSystemSettings,
            modifier = Modifier
                .fillMaxWidth()
                .height(46.dp),
            shape = RoundedCornerShape(13.dp),
            color = sem.iconWell,
        ) {
            Box(contentAlignment = Alignment.Center) {
                Text("管理手机系统通知渠道", style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
            }
        }
    }
}

@Composable
private fun SyncSheet(
    autoScreenshot: Boolean,
    offlineOps: List<OfflineOpEntity>,
    onToggleScreenshot: (Boolean) -> Unit,
    onRetryAll: () -> Unit,
    onRequestClear: () -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "同步与离线",
        subtitle = if (offlineOps.isEmpty()) "全部记录均已与电脑保持同步" else "当前有 ${offlineOps.size} 条离线记录等待补传",
        onDismiss = onDismiss,
    ) {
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
                    Text("新截图自动同步", style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                    Text("局域网在线时静默推至电脑剪贴板", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                }
                IosSwitch(checked = autoScreenshot, onCheckedChange = onToggleScreenshot)
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        if (offlineOps.isEmpty()) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    Icon(Icons.Outlined.CloudSync, contentDescription = null, tint = sem.onlineGreen, modifier = Modifier.size(20.dp))
                    Text("离线队列为空，所有操作均已幂等送达", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                }
            }
        } else {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Column {
                    offlineOps.take(5).forEachIndexed { idx, op ->
                        if (idx > 0) HairlineDivider()
                        Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 11.dp)) {
                            Text(
                                text = op.summary,
                                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                                color = sem.inkPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            Text(
                                text = "${op.kind} · 重试 ${op.retryCount} 次",
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = sem.inkSecondary,
                            )
                        }
                    }
                }
            }
            Spacer(modifier = Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Surface(
                    onClick = onRequestClear,
                    modifier = Modifier.height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    color = sem.offlineRedSoft,
                ) {
                    Box(modifier = Modifier.padding(horizontal = 18.dp), contentAlignment = Alignment.Center) {
                        Text("清空", style = MaterialTheme.typography.labelLarge, color = sem.offlineRed)
                    }
                }
                Button(
                    onClick = onRetryAll,
                    modifier = Modifier
                        .weight(1f)
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = sem.inkPrimary,
                        contentColor = MaterialTheme.colorScheme.background,
                    ),
                ) {
                    Text("立即全部补传", style = MaterialTheme.typography.labelLarge)
                }
            }
        }
    }
}

@Composable
private fun DiagnosticsSheet(
    activePc: PairedPc?,
    conn: ConnectionSnapshot,
    notifEnabled: Boolean,
    onRefresh: () -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "故障排查",
        subtitle = "查看当前连接链路与本地权限状态",
        onDismiss = onDismiss,
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(16.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                DiagRow("连接状态", if (conn.online) "在线" else "离线", if (conn.online) sem.onlineGreen else sem.offlineRed)
                HairlineDivider()
                DiagRow("当前主机", activePc?.pcName ?: "未配对", sem.inkPrimary)
                HairlineDivider()
                DiagRow("通信端点", conn.activeEndpoint.ifBlank { activePc?.lanBaseUrl ?: "-" }, sem.inkSecondary, mono = true)
                HairlineDivider()
                DiagRow("响应延迟", conn.latencyMs?.let { "${it}ms" } ?: "-", sem.inkSecondary, mono = true)
                HairlineDivider()
                DiagRow("唤醒 MAC", activePc?.wolMac?.ifBlank { "未获取" } ?: "-", if (!activePc?.wolMac.isNullOrBlank()) sem.inkPrimary else sem.warnAmber, mono = true)
                HairlineDivider()
                DiagRow("遥控权限", if (conn.permissions.remote) "已授权" else "未开启", if (conn.permissions.remote) sem.onlineGreen else sem.warnAmber)
                HairlineDivider()
                DiagRow("系统通知", if (notifEnabled) "已允许" else "未授权", if (notifEnabled) sem.onlineGreen else sem.warnAmber)
            }
        }
        Spacer(modifier = Modifier.height(14.dp))
        Button(
            onClick = onRefresh,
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
            Text("重新检测连接", style = MaterialTheme.typography.labelLarge)
        }
    }
}

@Composable
private fun DiagRow(
    label: String,
    value: String,
    valueColor: Color,
    mono: Boolean = false,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(label, style = MaterialTheme.typography.bodyMedium, color = sem.inkSecondary)
        Spacer(modifier = Modifier.width(12.dp))
        Text(
            text = value,
            style = MaterialTheme.typography.bodyMedium.copy(
                fontFamily = if (mono) FontFamily.Monospace else FontFamily.Default,
                fontFeatureSettings = "tnum",
            ),
            color = valueColor,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
            textAlign = TextAlign.End,
        )
    }
}

@Composable
private fun AboutSheet(
    conn: ConnectionSnapshot,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "",
        onDismiss = onDismiss,
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Image(
                painter = painterResource(id = R.drawable.daymark_brand_icon),
                contentDescription = "日迹伴侣图标",
                contentScale = ContentScale.Fit,
                modifier = Modifier
                    .size(72.dp)
                    .clip(RoundedCornerShape(18.dp)),
            )
            Spacer(modifier = Modifier.height(12.dp))
            Text("日迹伴侣", style = MaterialTheme.typography.headlineSmall, color = sem.inkPrimary)
            Text(
                text = "v${BuildConfig.VERSION_NAME} · 协议 v1",
                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                color = sem.inkSecondary,
                modifier = Modifier.padding(top = 3.dp),
            )
            Spacer(modifier = Modifier.height(18.dp))
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Column {
                    DiagRow("电脑端版本", conn.version.ifBlank { "未连接" }, sem.inkPrimary, mono = true)
                    HairlineDivider()
                    DiagRow("数据隐私", "局域网直连，无云端中转", sem.onlineGreen)
                    HairlineDivider()
                    DiagRow("签名安全", "HMAC-SHA256 + 防重放", sem.inkSecondary)
                }
            }
        }
    }
}
