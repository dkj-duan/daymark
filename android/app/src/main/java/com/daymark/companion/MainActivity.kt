package com.daymark.companion

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.runtime.LaunchedEffect
import kotlinx.coroutines.flow.MutableStateFlow
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.AutoMode
import androidx.compose.material.icons.outlined.AutoStories
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Devices
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.FolderOpen
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Info
import androidx.compose.material.icons.outlined.Key
import androidx.compose.material.icons.outlined.MonitorHeart
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material.icons.outlined.PlayCircle
import androidx.compose.material.icons.outlined.PowerSettingsNew
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.outlined.WarningAmber
import androidx.compose.material.icons.rounded.AutoStories
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Inbox
import androidx.compose.material.icons.rounded.MoreHoriz
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.domain.model.AppThemeMode
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.ConnectionSnapshot
import com.daymark.companion.domain.model.NoteSummary
import com.daymark.companion.domain.model.PairedPc
import com.daymark.companion.ui.ai.CopilotScreen
import com.daymark.companion.ui.auto.AutoRemoteScreen
import com.daymark.companion.ui.browse.BrowseFilesScreen
import com.daymark.companion.ui.components.DaymarkConfirmSheet
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.SettingsListRow
import com.daymark.companion.ui.dashboard.DashboardScreen
import com.daymark.companion.ui.home.HomeScreen
import com.daymark.companion.ui.pair.PairingScreen
import com.daymark.companion.ui.records.NoteDetailScreen
import com.daymark.companion.ui.records.RecordsScreen
import com.daymark.companion.ui.remote.RemoteScreen
import com.daymark.companion.ui.settings.SettingsScreen
import com.daymark.companion.ui.startup.FirstLaunchIntro
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.DaymarkTheme
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.ui.theme.LocalReducedMotion
import com.daymark.companion.ui.todo.TodoScreen
import com.daymark.companion.ui.totp.TotpVaultScreen
import com.daymark.companion.ui.transfer.TransferScreen
import kotlinx.coroutines.launch

private data class NavDest(
    val label: String,
    val selectedIcon: ImageVector,
    val unselectedIcon: ImageVector,
)

private val DESTINATIONS = listOf(
    NavDest("首页", Icons.Rounded.Home, Icons.Outlined.Home),
    NavDest("互传", Icons.Rounded.Inbox, Icons.Outlined.Inbox),
    NavDest("待办", Icons.Rounded.CheckCircle, Icons.Outlined.CheckCircle),
    NavDest("记录", Icons.Rounded.AutoStories, Icons.Outlined.AutoStories),
    NavDest("更多", Icons.Rounded.MoreHoriz, Icons.Outlined.MoreHoriz),
)

class MainActivity : ComponentActivity() {
    private val deepLinkDest = MutableStateFlow<Pair<String, Long>?>(null)
    private var resumedOnce = false

    override fun onResume() {
        super.onResume()
        val repo = (application as? DaymarkApp)?.container?.repository
        repo?.startRealtimeSync()
        if (resumedOnce) {
            repo?.bumpDataRevision()
        } else {
            resumedOnce = true
        }
    }

    override fun onPause() {
        super.onPause()
        (application as? DaymarkApp)?.container?.repository?.stopRealtimeSync()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        consumeIntent(intent)
        val container = (application as DaymarkApp).container
        val launchPreferences = getPreferences(MODE_PRIVATE)

        setContent {
            val themeMode by container.deviceStore.themeMode.collectAsState()
            val dynamicColor by container.deviceStore.useDynamicColor.collectAsState()
            val pendingDest by deepLinkDest.collectAsState()
            val dark = when (themeMode) {
                AppThemeMode.DARK -> true
                AppThemeMode.LIGHT -> false
                AppThemeMode.SYSTEM -> isSystemInDarkTheme()
            }
            DisposableEffect(dark) {
                enableEdgeToEdge(
                    statusBarStyle = if (dark) {
                        SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
                    } else {
                        SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
                    },
                    navigationBarStyle = if (dark) {
                        SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
                    } else {
                        SystemBarStyle.light(android.graphics.Color.TRANSPARENT, android.graphics.Color.TRANSPARENT)
                    },
                )
                onDispose {}
            }

            DaymarkTheme(themeMode = themeMode, useDynamicColor = dynamicColor) {
                FirstLaunchIntro(launchPreferences) {
                    DaymarkRoot(
                        container = container,
                        deepLinkDest = pendingDest,
                        onConsumeDeepLink = { deepLinkDest.value = null },
                    )
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        consumeIntent(intent)
    }

    private fun consumeIntent(intent: Intent?) {
        val dest = intent?.getStringExtra(EXTRA_OPEN_DEST)?.trim().orEmpty()
        if (dest.isNotEmpty()) {
            deepLinkDest.value = dest to System.nanoTime()
            intent?.removeExtra(EXTRA_OPEN_DEST)
        }
    }

    companion object {
        const val EXTRA_OPEN_DEST = "daymark_open_dest"
        const val DEST_TODO = "todo"
        const val DEST_OCR = "ocr"
        const val DEST_DASHBOARD = "dashboard"
        const val DEST_AI = "ai"
    }
}

@Composable
private fun DaymarkRoot(
    container: AppContainer,
    deepLinkDest: Pair<String, Long>? = null,
    onConsumeDeepLink: () -> Unit = {},
) {
    val pcs by container.deviceStore.pcs.collectAsState()
    val activePcId by container.deviceStore.activePcId.collectAsState()
    val conn by container.repository.connection.collectAsState()
    val snackbarHostState = remember { SnackbarHostState() }
    val scope = rememberCoroutineScope()

    var addingPc by rememberSaveable { mutableStateOf(false) }
    var showSettings by rememberSaveable { mutableStateOf(false) }
    var showRemote by rememberSaveable { mutableStateOf(false) }
    var showAi by rememberSaveable { mutableStateOf(false) }
    var showDashboard by rememberSaveable { mutableStateOf(false) }
    var showAuto by rememberSaveable { mutableStateOf(false) }
    var showBrowse by rememberSaveable { mutableStateOf(false) }
    var showTotp by rememberSaveable { mutableStateOf(false) }
    var openedNote by remember { mutableStateOf<NoteSummary?>(null) }
    var showMoreMenu by remember { mutableStateOf(false) }
    var confirmQuickWol by remember { mutableStateOf(false) }
    var currentTab by rememberSaveable { mutableIntStateOf(0) }
    var ocrTriggerNonce by remember { mutableIntStateOf(0) }
    var recordsSubTabTarget by remember { mutableIntStateOf(0) }
    var recordsSubTabNonce by remember { mutableIntStateOf(0) }

    val activePc = pcs.firstOrNull { it.pcId == activePcId } ?: pcs.firstOrNull()

    LaunchedEffect(activePcId, pcs.size) {
        if (activePc != null) {
            container.repository.restartRealtimeSyncIfActive()
        } else {
            container.repository.stopRealtimeSync()
        }
    }

    LaunchedEffect(deepLinkDest) {
        val dest = deepLinkDest?.first ?: return@LaunchedEffect
        showMoreMenu = false
        showSettings = false
        showRemote = false
        showAi = false
        showDashboard = false
        showAuto = false
        showBrowse = false
        showTotp = false
        openedNote = null
        when (dest) {
            MainActivity.DEST_TODO -> currentTab = 2
            MainActivity.DEST_OCR -> {
                currentTab = 1
                ocrTriggerNonce++
            }
            MainActivity.DEST_DASHBOARD -> showDashboard = true
            MainActivity.DEST_AI -> showAi = true
        }
        onConsumeDeepLink()
    }

    fun notify(msg: String) {
        scope.launch {
            snackbarHostState.currentSnackbarData?.dismiss()
            snackbarHostState.showSnackbar(msg)
        }
    }

    if (pcs.isEmpty() || addingPc) {
        BackHandler(enabled = pcs.isNotEmpty() && addingPc) { addingPc = false }
        PairingScreen(
            repository = container.repository,
            canGoBack = pcs.isNotEmpty(),
            onPaired = {
                addingPc = false
                notify("配对成功，已连接到电脑")
            },
            onBack = { addingPc = false },
        )
        return
    }

    // 独立二级页面：< 设置
    if (showSettings) {
        BackHandler { showSettings = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            SettingsScreen(
                repository = container.repository,
                screenshotObserver = container.screenshotObserver,
                onBack = { showSettings = false },
                onAddPc = {
                    showSettings = false
                    addingPc = true
                },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< AI 知识库
    if (showAi) {
        BackHandler { showAi = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            CopilotScreen(
                repository = container.repository,
                onBack = { showAi = false },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< 状态与监控
    if (showDashboard) {
        BackHandler { showDashboard = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            DashboardScreen(
                repository = container.repository,
                onBack = { showDashboard = false },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< 自动化任务（M18）
    if (showAuto) {
        BackHandler { showAuto = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            AutoRemoteScreen(
                repository = container.repository,
                onBack = { showAuto = false },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< 授权目录只读浏览（M19）
    if (showBrowse) {
        BackHandler { showBrowse = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            BrowseFilesScreen(
                repository = container.repository,
                transfers = container.transfers,
                onBack = { showBrowse = false },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< 指纹查 2FA 动态码（M20）
    if (showTotp) {
        BackHandler { showTotp = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            TotpVaultScreen(
                repository = container.repository,
                onBack = { showTotp = false },
                onNotify = ::notify,
            )
        }
        return
    }

    // 独立二级页面：< 电脑遥控（从「更多」弹窗进入）
    if (showRemote) {
        BackHandler { showRemote = false }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
        ) { _ ->
            RemoteScreen(
                repository = container.repository,
                onBack = { showRemote = false },
                onOpenSettings = {
                    showRemote = false
                    showSettings = true
                },
                onNotify = ::notify,
            )
        }
        return
    }

    BackHandler(enabled = openedNote != null) { openedNote = null }
    BackHandler(enabled = openedNote == null && currentTab != 0) { currentTab = 0 }

    val reducedMotion = LocalReducedMotion.current
    val unreadInboxBadge by container.repository.unreadInboxBadge.collectAsState()

    // 进入「记录」页后立即清除当前待整理收件红点，有新收件进来时才会再提示
    LaunchedEffect(currentTab, conn.inboxPending) {
        if (currentTab == 3) {
            container.repository.markInboxSeen(conn.inboxPending)
        }
    }

    val badgeFor: (Int) -> Int = { index ->
        when (index) {
            2 -> conn.todoToday
            3 -> if (currentTab == 3) 0 else unreadInboxBadge
            else -> 0
        }
    }

    Box(modifier = Modifier.fillMaxSize()) {
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
            bottomBar = {
                MinimalBottomTabBar(
                    currentTab = currentTab,
                    moreSheetOpen = showMoreMenu,
                    badgeFor = badgeFor,
                    onSelect = { idx ->
                        if (idx == 4) {
                            showMoreMenu = true
                        } else {
                            currentTab = idx
                        }
                    },
                )
            },
        ) { inner ->
            AnimatedContent(
                targetState = currentTab,
                transitionSpec = {
                    if (reducedMotion) {
                        fadeIn(tween(0)) togetherWith fadeOut(tween(0))
                    } else {
                        val forward = targetState >= initialState
                        val enterOffset = { fullWidth: Int -> if (forward) fullWidth / 12 else -fullWidth / 12 }
                        val exitOffset = { fullWidth: Int -> if (forward) -fullWidth / 16 else fullWidth / 16 }
                        (slideInHorizontally(
                            initialOffsetX = enterOffset,
                            animationSpec = tween(220, easing = DaymarkMotion.EaseOut),
                        ) + fadeIn(
                            animationSpec = tween(200, easing = DaymarkMotion.EaseOut),
                        )).togetherWith(
                            slideOutHorizontally(
                                targetOffsetX = exitOffset,
                                animationSpec = tween(160, easing = DaymarkMotion.EaseOut),
                            ) + fadeOut(
                                animationSpec = tween(140),
                            ),
                        )
                    }
                },
                modifier = Modifier
                    .fillMaxSize()
                    .padding(bottom = inner.calculateBottomPadding()),
                label = "minimalTabDirectionalSlide",
            ) { tab ->
                when (tab) {
                    0 -> HomeScreen(
                        repository = container.repository,
                        transfers = container.transfers,
                        onOpenAi = { showAi = true },
                        onOpenDashboard = { showDashboard = true },
                        onOpenRemote = { showRemote = true },
                        onOpenTotp = { showTotp = true },
                        onOpenTransfer = { currentTab = 1 },
                        onTriggerOcr = {
                            currentTab = 1
                            ocrTriggerNonce++
                        },
                        onOpenTodos = { currentTab = 2 },
                        onOpenRecordsTab = { sub ->
                            recordsSubTabTarget = sub
                            recordsSubTabNonce++
                            currentTab = 3
                        },
                        onOpenNote = { note -> openedNote = note },
                        onWakeOnLan = {
                            if (activePc?.wolMac.isNullOrBlank()) {
                                notify("尚未获取网卡 MAC，请先重启电脑端刷新或在「设置 → 主机」填写")
                                showSettings = true
                            } else {
                                confirmQuickWol = true
                            }
                        },
                        onNotify = ::notify,
                    )
                    1 -> TransferScreen(
                        repository = container.repository,
                        transfers = container.transfers,
                        onAddPc = { addingPc = true },
                        onOpenSettings = { showSettings = true },
                        onNotify = ::notify,
                        ocrTriggerNonce = ocrTriggerNonce,
                        onConsumeOcrTrigger = { ocrTriggerNonce = 0 },
                    )
                    2 -> TodoScreen(
                        repository = container.repository,
                        onNotify = ::notify,
                    )
                    else -> RecordsScreen(
                        repository = container.repository,
                        onOpenAi = { showAi = true },
                        onOpenNote = { note -> openedNote = note },
                        onNotify = ::notify,
                        initialSubTab = recordsSubTabTarget,
                        subTabNonce = recordsSubTabNonce,
                    )
                }
            }
        }

        // 独立全屏二级页：笔记详情（覆盖在主列表上方，返回时 100% 保留列表滚动位置、分页与筛选状态）
        AnimatedVisibility(
            visible = openedNote != null,
            enter = if (reducedMotion) {
                fadeIn(tween(0))
            } else {
                slideInHorizontally(
                    initialOffsetX = { it / 5 },
                    animationSpec = tween(DaymarkMotion.SHEET_MS, easing = DaymarkMotion.EaseOut),
                ) + fadeIn(tween(DaymarkMotion.STATE_MS, easing = DaymarkMotion.EaseOut))
            },
            exit = if (reducedMotion) {
                fadeOut(tween(0))
            } else {
                slideOutHorizontally(
                    targetOffsetX = { it / 6 },
                    animationSpec = tween(DaymarkMotion.STATE_MS, easing = DaymarkMotion.EaseOut),
                ) + fadeOut(tween(DaymarkMotion.STATE_MS, easing = DaymarkMotion.EaseOut))
            },
            modifier = Modifier.fillMaxSize(),
        ) {
            openedNote?.let { note ->
                Scaffold(
                    containerColor = MaterialTheme.colorScheme.background,
                    snackbarHost = { DaymarkSnackbarHost(hostState = snackbarHostState) },
                ) { _ ->
                    NoteDetailScreen(
                        summary = note,
                        repository = container.repository,
                        onBack = { openedNote = null },
                        onNotify = ::notify,
                    )
                }
            }
        }
    }

    // 点击底部「更多」弹出的工具与功能抽屉（不直接跳转覆盖页面）
    if (showMoreMenu) {
        MoreMenuSheet(
            activePc = activePc,
            conn = conn,
            onDismiss = { showMoreMenu = false },
            onOpenAi = {
                showMoreMenu = false
                showAi = true
            },
            onOpenDashboard = {
                showMoreMenu = false
                showDashboard = true
            },
            onOpenRemote = {
                showMoreMenu = false
                showRemote = true
            },
            onOpenAuto = {
                showMoreMenu = false
                showAuto = true
            },
            onOpenBrowse = {
                showMoreMenu = false
                showBrowse = true
            },
            onOpenTotp = {
                showMoreMenu = false
                showTotp = true
            },
            onWakeOnLan = {
                showMoreMenu = false
                if (activePc?.wolMac.isNullOrBlank()) {
                    notify("尚未获取网卡 MAC，请先重启电脑端刷新或在「设置 → 主机」填写")
                    showSettings = true
                } else {
                    confirmQuickWol = true
                }
            },
            onOpenSettings = {
                showMoreMenu = false
                showSettings = true
            },
            onAddPc = {
                showMoreMenu = false
                addingPc = true
            },
        )
    }

    if (confirmQuickWol && activePc != null) {
        DaymarkConfirmSheet(
            icon = Icons.Outlined.PowerSettingsNew,
            title = "远程唤醒「${activePc.pcName}」？",
            message = "将通过局域网向有线网卡 ${activePc.wolMac} 发送 Wake-on-LAN 魔术包。需电脑已插网线并在 BIOS 与网卡中开启网络唤醒。",
            confirmLabel = "立即发送唤醒包",
            onConfirm = {
                confirmQuickWol = false
                scope.launch {
                    when (val r = container.repository.sendWakeOnLan(activePc)) {
                        is AppResult.Success -> notify(r.data)
                        is AppResult.Failure -> notify(r.message)
                    }
                }
            },
            onDismiss = { confirmQuickWol = false },
        )
    }
}

@Composable
private fun MoreMenuSheet(
    activePc: PairedPc?,
    conn: ConnectionSnapshot,
    onDismiss: () -> Unit,
    onOpenAi: () -> Unit,
    onOpenDashboard: () -> Unit,
    onOpenRemote: () -> Unit,
    onOpenAuto: () -> Unit,
    onOpenBrowse: () -> Unit,
    onOpenTotp: () -> Unit,
    onWakeOnLan: () -> Unit,
    onOpenSettings: () -> Unit,
    onAddPc: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val hostHint = when {
        activePc == null -> "未配对电脑"
        conn.online && conn.latencyMs != null -> "${activePc.pcName} · ${conn.latencyMs}ms · 在线"
        conn.online -> "${activePc.pcName} · 在线"
        else -> "${activePc.pcName} · 离线（支持局域网唤醒）"
    }
    val hasMac = !activePc?.wolMac.isNullOrBlank()

    DaymarkSheetScaffold(
        title = "更多工具",
        subtitle = hostHint,
        onDismiss = onDismiss,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
        ) {
        // 卡片 1：随身工作台（AI 知识库 + 状态与监控）
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                SettingsListRow(
                    icon = Icons.Outlined.AutoAwesome,
                    title = "AI 知识库问答",
                    value = if (conn.permissions.ai) "12 源本机检索" else "未授权",
                    valueColor = if (conn.permissions.ai) sem.inkTertiary else sem.warnAmber,
                    onClick = onOpenAi,
                )
                HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                SettingsListRow(
                    icon = Icons.Outlined.MonitorHeart,
                    title = "状态与监控",
                    value = "资源 · 站点 · 任务",
                    onClick = onOpenDashboard,
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // 卡片 2：受控运维与安全（自动化遥控 · 授权目录浏览 · 指纹查 2FA）
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                SettingsListRow(
                    icon = Icons.Outlined.AutoMode,
                    title = "自动化任务",
                    value = if (conn.permissions.auto) "远程触发" else "需电脑授权",
                    valueColor = if (conn.permissions.auto) sem.inkTertiary else sem.warnAmber,
                    onClick = onOpenAuto,
                )
                HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                SettingsListRow(
                    icon = Icons.Outlined.FolderOpen,
                    title = "授权目录浏览",
                    value = if (conn.permissions.browse) "只读白名单" else "需电脑授权",
                    valueColor = if (conn.permissions.browse) sem.inkTertiary else sem.warnAmber,
                    onClick = onOpenBrowse,
                )
                HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                SettingsListRow(
                    icon = Icons.Outlined.Key,
                    title = "2FA 动态码",
                    value = if (conn.permissions.totp) "指纹保护" else "需电脑授权",
                    valueColor = if (conn.permissions.totp) sem.onlineGreen else sem.warnAmber,
                    onClick = onOpenTotp,
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // 卡片 3：电脑遥控与远程唤醒
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                SettingsListRow(
                    icon = Icons.Outlined.PlayCircle,
                    title = "电脑遥控",
                    value = if (conn.permissions.remote) "媒体 · 快捷键 · 画面" else "未授权",
                    valueColor = if (conn.permissions.remote) sem.inkTertiary else sem.warnAmber,
                    onClick = onOpenRemote,
                )
                HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                SettingsListRow(
                    icon = Icons.Outlined.PowerSettingsNew,
                    title = "远程开机 (WOL)",
                    value = if (hasMac) "已就绪" else "待配置 MAC",
                    valueColor = if (hasMac) sem.onlineGreen else sem.warnAmber,
                    onClick = onWakeOnLan,
                )
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // 卡片 4：独立设置与主机配对
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(18.dp),
            color = MaterialTheme.colorScheme.background,
        ) {
            Column {
                SettingsListRow(
                    icon = Icons.Outlined.Settings,
                    title = "设置",
                    value = "主机 · 外观 · 通知",
                    onClick = onOpenSettings,
                )
                HairlineDivider(startIndent = 53.dp, endIndent = 18.dp)
                SettingsListRow(
                    icon = Icons.Outlined.Devices,
                    title = "配对新电脑",
                    onClick = onAddPc,
                )
            }
        }
        }
    }
}

@Composable
private fun DaymarkSnackbarHost(hostState: SnackbarHostState) {
    val sem = LocalDaymarkSemantics.current
    SnackbarHost(hostState = hostState) { data ->
        val msg = data.visuals.message
        val kind = remember(msg) { classifyNotifyMessage(msg) }
        val accent = when (kind) {
            NotifyKind.SUCCESS -> sem.onlineGreen
            NotifyKind.WARNING -> sem.warnAmber
            NotifyKind.ERROR -> sem.offlineRed
            NotifyKind.INFO -> MaterialTheme.colorScheme.background.copy(alpha = 0.78f)
        }
        val icon = when (kind) {
            NotifyKind.SUCCESS -> Icons.Outlined.CheckCircle
            NotifyKind.WARNING -> Icons.Outlined.WarningAmber
            NotifyKind.ERROR -> Icons.Outlined.ErrorOutline
            NotifyKind.INFO -> Icons.Outlined.Info
        }
        Surface(
            onClick = { data.dismiss() },
            modifier = Modifier
                .padding(horizontal = 16.dp, vertical = 12.dp)
                .fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            color = sem.inkPrimary,
            border = BorderStroke(0.5.dp, sem.subtleStroke.copy(alpha = 0.25f)),
            shadowElevation = 4.dp,
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = accent,
                    modifier = Modifier.size(18.dp),
                )
                Spacer(modifier = Modifier.width(10.dp))
                Text(
                    text = msg,
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                    color = MaterialTheme.colorScheme.background,
                    modifier = Modifier.weight(1f),
                )
            }
        }
    }
}

private enum class NotifyKind { SUCCESS, WARNING, ERROR, INFO }

private fun classifyNotifyMessage(msg: String): NotifyKind {
    return when {
        msg.contains("失败") || msg.contains("错误") || msg.contains("异常") || msg.contains("不可达") || msg.contains("断开") -> NotifyKind.ERROR
        msg.contains("请先") || msg.contains("需要") || msg.contains("暂未") || msg.contains("尚未") || msg.contains("离线暂存") || msg.contains("为空") || msg.contains("已移除") -> NotifyKind.WARNING
        msg.contains("已") || msg.contains("成功") || msg.contains("完成") -> NotifyKind.SUCCESS
        else -> NotifyKind.INFO
    }
}

/** 极简黑白单色底部 Tab 栏：弹簧滑动选中胶囊 + 图标按压缩放/弹跳 + 0.5dp 顶部细线。 */
@Composable
private fun MinimalBottomTabBar(
    currentTab: Int,
    moreSheetOpen: Boolean,
    badgeFor: (Int) -> Int,
    onSelect: (Int) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val activeSlot = if (moreSheetOpen) 4 else currentTab.coerceIn(0, DESTINATIONS.lastIndex)

    Surface(
        color = sem.tabBarBg,
        shadowElevation = 0.dp,
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
            BoxWithConstraints(
                modifier = Modifier
                    .fillMaxWidth()
                    .navigationBarsPadding()
                    .height(62.dp),
            ) {
                val countTabs = DESTINATIONS.size
                val slotWidth = maxWidth / countTabs
                val pillWidth = 54.dp
                val pillHeight = 30.dp
                val targetPillX = slotWidth * activeSlot + (slotWidth - pillWidth) / 2f
                val animatedPillX by animateDpAsState(
                    targetValue = targetPillX,
                    animationSpec = if (reduced) {
                        tween(0)
                    } else {
                        spring(
                            dampingRatio = 0.76f,
                            stiffness = 460f,
                        )
                    },
                    label = "tabSlidingPillX",
                )

                // 底层弹簧滑动胶囊（跨 5 个 Tab 丝滑平移）
                Box(
                    modifier = Modifier
                        .offset(x = animatedPillX, y = 7.dp)
                        .width(pillWidth)
                        .height(pillHeight)
                        .clip(CircleShape)
                        .background(sem.iconWell)
                        .border(0.5.dp, sem.subtleStroke.copy(alpha = 0.65f), CircleShape),
                )

                Row(
                    modifier = Modifier.fillMaxSize(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    DESTINATIONS.forEachIndexed { idx, dest ->
                        val selected = idx == activeSlot
                        val count = badgeFor(idx)
                        val interaction = remember { MutableInteractionSource() }
                        val pressed by interaction.collectIsPressedAsState()

                        val tint by animateColorAsState(
                            targetValue = if (selected) sem.tabActive else sem.tabInactive,
                            animationSpec = tween(DaymarkMotion.STATE_MS),
                            label = "tabTint$idx",
                        )
                        val pressScale by animateFloatAsState(
                            targetValue = if (pressed && !reduced) 0.88f else 1f,
                            animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
                            label = "tabPress$idx",
                        )
                        val liftY by animateDpAsState(
                            targetValue = if (selected && !reduced) (-1.5).dp else 0.dp,
                            animationSpec = spring(
                                dampingRatio = Spring.DampingRatioMediumBouncy,
                                stiffness = Spring.StiffnessMedium,
                            ),
                            label = "tabLift$idx",
                        )
                        val selectPop = remember { Animatable(1f) }
                        LaunchedEffect(selected) {
                            if (selected && !reduced) {
                                selectPop.snapTo(0.86f)
                                selectPop.animateTo(
                                    targetValue = 1f,
                                    animationSpec = spring(
                                        dampingRatio = 0.48f,
                                        stiffness = 520f,
                                    ),
                                )
                            } else {
                                selectPop.snapTo(1f)
                            }
                        }

                        Column(
                            modifier = Modifier
                                .weight(1f)
                                .height(62.dp)
                                .clickable(
                                    interactionSource = interaction,
                                    indication = null,
                                ) {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    onSelect(idx)
                                },
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center,
                        ) {
                            Box(
                                modifier = Modifier
                                    .width(pillWidth)
                                    .height(pillHeight)
                                    .offset(y = liftY)
                                    .graphicsLayer {
                                        val s = pressScale * selectPop.value
                                        scaleX = s
                                        scaleY = s
                                    },
                                contentAlignment = Alignment.Center,
                            ) {
                                Box(contentAlignment = Alignment.TopEnd) {
                                    Icon(
                                        imageVector = if (selected) dest.selectedIcon else dest.unselectedIcon,
                                        contentDescription = dest.label,
                                        tint = tint,
                                        modifier = Modifier.size(22.dp),
                                    )
                                    if (count > 0) {
                                        Box(
                                            modifier = Modifier
                                                .offset(x = 9.dp, y = (-4).dp)
                                                .border(1.5.dp, sem.tabBarBg, CircleShape)
                                                .clip(CircleShape)
                                                .background(sem.offlineRed)
                                                .padding(horizontal = 4.5.dp, vertical = 1.dp),
                                            contentAlignment = Alignment.Center,
                                        ) {
                                            Text(
                                                text = if (count > 99) "99+" else "$count",
                                                color = Color.White,
                                                fontSize = 9.sp,
                                                lineHeight = 10.sp,
                                                fontWeight = FontWeight.SemiBold,
                                            )
                                        }
                                    }
                                }
                            }
                            Text(
                                text = dest.label,
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                                color = tint,
                                modifier = Modifier.padding(top = 2.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}
