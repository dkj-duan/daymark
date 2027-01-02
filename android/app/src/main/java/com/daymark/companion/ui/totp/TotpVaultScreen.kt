package com.daymark.companion.ui.totp

import android.app.Activity
import android.app.KeyguardManager
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import android.os.PersistableBundle
import android.provider.Settings
import android.view.WindowManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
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
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Fingerprint
import androidx.compose.material.icons.outlined.Key
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Star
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
import androidx.compose.runtime.DisposableEffect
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
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.TotpAccountItem
import com.daymark.companion.domain.model.TotpCodeResult
import com.daymark.companion.domain.model.TotpListResult
import com.daymark.companion.ui.auto.PermissionGateCard
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private enum class BiometricGateState {
    PENDING,
    AUTHENTICATED,
    NO_DEVICE_LOCK,
    FAILED,
}

/**
 * M20：指纹查 2FA 动态码（高敏双闸门保护）：
 * - 进入页面即开启 FLAG_SECURE 防截屏与多任务缩略图泄密，离开即还原；
 * - 手机端先经原生 BiometricPrompt（指纹 / 面容 / 锁屏密码）验证；
 * - 电脑端需同时开启 totp 权限且密码库已解锁；
 * - 绝不暴露密码明文与 TOTP 种子，绝不落盘，复制走 EXTRA_IS_SENSITIVE 掩码保护。
 */
@Composable
fun TotpVaultScreen(
    repository: CompanionRepository,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val activity = remember(context) { context.findActivity() }
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    val conn by repository.connection.collectAsState()

    // 防截屏 / 防最近任务缩略图泄露
    DisposableEffect(activity) {
        val window = activity?.window
        val hadSecure = ((window?.attributes?.flags ?: 0) and WindowManager.LayoutParams.FLAG_SECURE) != 0
        window?.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        onDispose {
            if (!hadSecure) {
                window?.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
            }
        }
    }

    var authState by remember { mutableStateOf(BiometricGateState.PENDING) }
    var authHint by remember { mutableStateOf("请验证本机生物识别或锁屏密码后查看动态码") }

    var loading by remember { mutableStateOf(false) }
    var listResult by remember { mutableStateOf<TotpListResult?>(null) }
    var permissionDenied by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf<String?>(null) }

    var activeItemId by remember { mutableStateOf<String?>(null) }
    var activeCode by remember { mutableStateOf<TotpCodeResult?>(null) }
    var codeRemaining by remember { mutableIntStateOf(0) }
    var codeLoading by remember { mutableStateOf(false) }
    var copiedId by remember { mutableStateOf<String?>(null) }

    fun loadItems(manual: Boolean = false) {
        scope.launch {
            loading = true
            errorMsg = null
            if (manual) repository.refreshStatus()
            when (val r = repository.fetchTotpItems()) {
                is AppResult.Success -> {
                    listResult = r.data
                    permissionDenied = false
                    if (r.data.locked) {
                        activeItemId = null
                        activeCode = null
                    }
                    if (manual) onNotify("2FA 列表已更新")
                }
                is AppResult.Failure -> {
                    if (r.httpStatus == 403 || r.code == "PERMISSION_DENIED") {
                        permissionDenied = true
                    } else {
                        errorMsg = r.message
                        if (manual) onNotify(r.message)
                    }
                }
            }
            loading = false
        }
    }

    fun fetchLiveCode(entryId: String) {
        scope.launch {
            activeItemId = entryId
            codeLoading = true
            when (val r = repository.fetchTotpCode(entryId)) {
                is AppResult.Success -> {
                    activeCode = r.data
                    codeRemaining = r.data.remaining.coerceIn(1, r.data.period)
                }
                is AppResult.Failure -> {
                    if (r.httpStatus == 423 || r.code == "VAULT_LOCKED") {
                        listResult = listResult?.copy(locked = true)
                        activeCode = null
                        activeItemId = null
                    }
                    onNotify(r.message)
                }
            }
            codeLoading = false
        }
    }

    val confirmCredentialLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            authState = BiometricGateState.AUTHENTICATED
        } else {
            authState = BiometricGateState.FAILED
            authHint = "身份验证已取消，点击下方按钮重试"
        }
    }

    fun triggerBiometricGate() {
        val act = activity
        val km = context.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        val hasDeviceLock = km?.isDeviceSecure == true

        if (!hasDeviceLock) {
            authState = BiometricGateState.NO_DEVICE_LOCK
            authHint = "当前设备尚未设置指纹或锁屏密码，为保护账号安全，需先在系统设置中开启锁屏保护。"
            return
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P && act != null) {
            authState = BiometricGateState.PENDING
            val builder = BiometricPrompt.Builder(act)
                .setTitle("验证身份以查看 2FA 动态码")
                .setSubtitle("动态码仅实时读取，不在手机本地保存")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                builder.setAllowedAuthenticators(
                    BiometricManager.Authenticators.BIOMETRIC_STRONG or
                        BiometricManager.Authenticators.BIOMETRIC_WEAK or
                        BiometricManager.Authenticators.DEVICE_CREDENTIAL
                )
            } else if (Build.VERSION.SDK_INT == Build.VERSION_CODES.Q) {
                @Suppress("DEPRECATION")
                builder.setDeviceCredentialAllowed(true)
            } else {
                // API 28 无 setDeviceCredentialAllowed，直接走 Keyguard 锁屏确认
                @Suppress("DEPRECATION")
                val intent = km?.createConfirmDeviceCredentialIntent(
                    "验证身份以查看 2FA 动态码",
                    "动态码仅实时读取，不在手机本地保存",
                )
                if (intent != null) {
                    confirmCredentialLauncher.launch(intent)
                    return
                }
            }

            runCatching {
                val prompt = builder.build()
                val executor = ContextCompat.getMainExecutor(act)
                val cancelSignal = CancellationSignal()
                prompt.authenticate(
                    cancelSignal,
                    executor,
                    object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult?) {
                            authState = BiometricGateState.AUTHENTICATED
                        }

                        override fun onAuthenticationError(errorCode: Int, errString: CharSequence?) {
                            authState = BiometricGateState.FAILED
                            authHint = errString?.toString()?.takeIf { it.isNotBlank() }
                                ?: "身份验证未完成，点击重试"
                        }

                        override fun onAuthenticationFailed() {
                            authHint = "识别未匹配，请重试"
                        }
                    },
                )
            }.onFailure {
                @Suppress("DEPRECATION")
                val intent = km?.createConfirmDeviceCredentialIntent(
                    "验证身份以查看 2FA 动态码",
                    "动态码仅实时读取，不在手机本地保存",
                )
                if (intent != null) {
                    confirmCredentialLauncher.launch(intent)
                } else {
                    authState = BiometricGateState.FAILED
                    authHint = "无法唤起系统生物识别，请重试"
                }
            }
        } else {
            @Suppress("DEPRECATION")
            val intent = km?.createConfirmDeviceCredentialIntent(
                "验证身份以查看 2FA 动态码",
                "动态码仅实时读取，不在手机本地保存",
            )
            if (intent != null) {
                confirmCredentialLauncher.launch(intent)
            } else {
                authState = BiometricGateState.NO_DEVICE_LOCK
            }
        }
    }

    LaunchedEffect(Unit) {
        triggerBiometricGate()
    }

    LaunchedEffect(authState) {
        if (authState == BiometricGateState.AUTHENTICATED) {
            loadItems()
        }
    }

    // 实时倒计时 + 到期自动刷新 6 位动态码
    LaunchedEffect(activeItemId, activeCode?.code) {
        val id = activeItemId ?: return@LaunchedEffect
        val current = activeCode ?: return@LaunchedEffect
        var left = current.remaining.coerceIn(1, current.period)
        codeRemaining = left
        while (left > 0) {
            delay(1000L)
            left -= 1
            codeRemaining = left
        }
        // 倒计时归零自动向电脑拉取下一周期动态码
        if (activeItemId == id) {
            fetchLiveCode(id)
        }
    }

    LaunchedEffect(copiedId) {
        if (copiedId != null) {
            delay(1800L)
            copiedId = null
        }
    }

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
                    text = "2FA 动态码",
                    style = MaterialTheme.typography.titleLarge,
                    color = sem.inkPrimary,
                )
                Text(
                    text = "${conn.pcName.ifBlank { "电脑" }} · 防截屏 · 不落盘",
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkSecondary,
                )
            }
            Surface(
                shape = CircleShape,
                color = sem.iconWell,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Shield,
                        contentDescription = null,
                        tint = sem.onlineGreen,
                        modifier = Modifier.size(13.dp),
                    )
                    Text(
                        text = "安全视图",
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.inkSecondary,
                    )
                }
            }
        }

        if (authState != BiometricGateState.AUTHENTICATED) {
            // 生物识别闸门拦截视图
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 24.dp),
                contentAlignment = Alignment.Center,
            ) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(20.dp),
                    color = sem.cardSurface,
                    border = BorderStroke(0.5.dp, sem.subtleStroke),
                ) {
                    Column(
                        modifier = Modifier.padding(horizontal = 24.dp, vertical = 28.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(56.dp)
                                .clip(RoundedCornerShape(16.dp))
                                .background(sem.iconWell),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = if (authState == BiometricGateState.NO_DEVICE_LOCK) {
                                    Icons.Outlined.Lock
                                } else {
                                    Icons.Outlined.Fingerprint
                                },
                                contentDescription = null,
                                tint = sem.inkPrimary,
                                modifier = Modifier.size(28.dp),
                            )
                        }
                        Text(
                            text = if (authState == BiometricGateState.NO_DEVICE_LOCK) {
                                "需要先设置手机锁屏保护"
                            } else {
                                "验证本机身份"
                            },
                            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = sem.inkPrimary,
                            textAlign = TextAlign.Center,
                        )
                        Text(
                            text = authHint,
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                            textAlign = TextAlign.Center,
                        )
                        Spacer(modifier = Modifier.height(6.dp))
                        if (authState == BiometricGateState.NO_DEVICE_LOCK) {
                            Button(
                                onClick = {
                                    runCatching {
                                        context.startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS))
                                    }.onFailure {
                                        onNotify("请在手机「设置 → 安全与锁屏」中开启锁屏密码或指纹")
                                    }
                                },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(46.dp),
                                shape = RoundedCornerShape(13.dp),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = sem.inkPrimary,
                                    contentColor = MaterialTheme.colorScheme.background,
                                ),
                            ) {
                                Text("前往系统安全设置")
                            }
                        } else {
                            Button(
                                onClick = { triggerBiometricGate() },
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(46.dp),
                                shape = RoundedCornerShape(13.dp),
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = sem.inkPrimary,
                                    contentColor = MaterialTheme.colorScheme.background,
                                ),
                            ) {
                                Text("指纹 / 锁屏验证")
                            }
                        }
                    }
                }
            }
            return@Column
        }

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { loadItems(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(bottom = 28.dp),
            ) {
                if (permissionDenied) {
                    item {
                        Spacer(modifier = Modifier.height(16.dp))
                        PermissionGateCard(
                            title = "电脑端尚未开启 2FA 动态码授权",
                            body = "2FA 动态码采用电脑授权 + 电脑密码库解锁 + 手机生物识别三重门禁。请到电脑端「手机互传」右侧为当前手机开启「允许指纹查 2FA」，再下拉刷新。",
                        )
                    }
                } else if (!errorMsg.isNullOrBlank() && listResult == null) {
                    item {
                        EmptyStateView(
                            icon = Icons.Outlined.Key,
                            title = "暂时无法获取 2FA 条目",
                            subtitle = errorMsg.orEmpty(),
                        )
                    }
                } else if (listResult?.hasVault == false) {
                    item {
                        EmptyStateView(
                            icon = Icons.Outlined.Key,
                            title = "电脑端尚未初始化密码库",
                            subtitle = "在电脑端「密码库」创建并添加带 2FA 密钥的账号后即可在此查看",
                        )
                    }
                } else if (listResult?.locked == true) {
                    item {
                        Spacer(modifier = Modifier.height(16.dp))
                        PermissionGateCard(
                            title = "电脑端密码库已锁定",
                            body = "为保障凭证安全，手机端绝不接触密码库主密码。请先在电脑端解锁「密码库」，随后在此下拉刷新即可读取 6 位动态码。",
                        )
                    }
                } else {
                    val items = listResult?.items.orEmpty()
                    if (items.isEmpty() && !loading) {
                        item {
                            EmptyStateView(
                                icon = Icons.Outlined.Key,
                                title = "暂无带 2FA 的账号",
                                subtitle = "仅展示已配置 TOTP 二次验证的条目，密码明文与密钥永不下发手机",
                            )
                        }
                    } else if (items.isNotEmpty()) {
                        item {
                            MinimalSectionTitle(title = "点击账号实时生成 6 位动态码", count = items.size)
                        }
                        item {
                            GroupedListCard {
                                items.forEachIndexed { idx, item ->
                                    if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                    val expanded = activeItemId == item.id
                                    TotpAccountRow(
                                        item = item,
                                        expanded = expanded,
                                        loadingCode = expanded && codeLoading,
                                        codeResult = if (expanded) activeCode else null,
                                        remaining = if (expanded) codeRemaining else 0,
                                        copied = copiedId == item.id,
                                        onSelect = {
                                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                            if (expanded) {
                                                activeItemId = null
                                                activeCode = null
                                            } else {
                                                fetchLiveCode(item.id)
                                            }
                                        },
                                        onCopy = { code ->
                                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                            copySensitiveCode(context, code)
                                            copiedId = item.id
                                            onNotify("已复制 6 位动态码（敏感内容已掩码）")
                                        },
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TotpAccountRow(
    item: TotpAccountItem,
    expanded: Boolean,
    loadingCode: Boolean,
    codeResult: TotpCodeResult?,
    remaining: Int,
    copied: Boolean,
    onSelect: () -> Unit,
    onCopy: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onSelect)
            .padding(horizontal = 16.dp, vertical = 14.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text(
                        text = item.title,
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                        color = sem.inkPrimary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (item.favorite) {
                        Icon(
                            imageVector = Icons.Rounded.Star,
                            contentDescription = "常用",
                            tint = sem.warnAmber,
                            modifier = Modifier.size(14.dp),
                        )
                    }
                }
                if (item.usernameMasked.isNotBlank()) {
                    Text(
                        text = item.usernameMasked,
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(top = 2.dp),
                    )
                }
            }
            Surface(
                shape = CircleShape,
                color = if (expanded) sem.inkPrimary else sem.iconWell,
            ) {
                Text(
                    text = if (expanded) "收起" else "获取动态码",
                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                    color = if (expanded) MaterialTheme.colorScheme.background else sem.inkSecondary,
                    modifier = Modifier.padding(horizontal = 11.dp, vertical = 6.dp),
                )
            }
        }

        AnimatedVisibility(
            visible = expanded,
            enter = expandVertically() + fadeIn(),
            exit = shrinkVertically() + fadeOut(),
        ) {
            Surface(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 12.dp),
                shape = RoundedCornerShape(14.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                if (loadingCode && codeResult == null) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 18.dp),
                        horizontalArrangement = Arrangement.Center,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                        Spacer(modifier = Modifier.width(8.dp))
                        Text("实时计算动态码…", style = MaterialTheme.typography.bodySmall, color = sem.inkSecondary)
                    }
                } else if (codeResult != null) {
                    val urgent = remaining <= 7
                    val barColor = if (urgent) sem.offlineRed else sem.onlineGreen
                    val progress = (remaining.toFloat() / codeResult.period.coerceAtLeast(1).toFloat()).coerceIn(0f, 1f)
                    val formatted = if (codeResult.code.length == 6) {
                        "${codeResult.code.substring(0, 3)} ${codeResult.code.substring(3)}"
                    } else {
                        codeResult.code
                    }
                    Column(
                        modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = formatted,
                                style = MaterialTheme.typography.headlineMedium.copy(
                                    fontFamily = FontFamily.Monospace,
                                    fontWeight = FontWeight.Bold,
                                    letterSpacing = 2.sp,
                                    fontFeatureSettings = "tnum",
                                ),
                                color = if (urgent) sem.offlineRed else sem.inkPrimary,
                            )
                            Surface(
                                onClick = { onCopy(codeResult.code) },
                                shape = CircleShape,
                                color = if (copied) sem.onlineGreen else sem.inkPrimary,
                            ) {
                                Row(
                                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(4.dp),
                                ) {
                                    Icon(
                                        imageVector = if (copied) Icons.Rounded.Check else Icons.Outlined.ContentCopy,
                                        contentDescription = null,
                                        tint = if (copied) Color.White else MaterialTheme.colorScheme.background,
                                        modifier = Modifier.size(14.dp),
                                    )
                                    Text(
                                        text = if (copied) "已复制" else "复制",
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                        color = if (copied) Color.White else MaterialTheme.colorScheme.background,
                                    )
                                }
                            }
                        }
                        LinearProgressIndicator(
                            progress = { progress },
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(4.dp)
                                .clip(CircleShape),
                            color = barColor,
                            trackColor = sem.pillTrack,
                            gapSize = 0.dp,
                            drawStopIndicator = {},
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = if (urgent) "即将刷新下一周期" else "每 ${codeResult.period} 秒自动刷新",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (urgent) sem.offlineRed else sem.inkTertiary,
                            )
                            Text(
                                text = "${remaining}s",
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = FontWeight.SemiBold,
                                    fontFeatureSettings = "tnum",
                                ),
                                color = barColor,
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun copySensitiveCode(context: Context, code: String) {
    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
    val clip = ClipData.newPlainText("2FA", code)
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
        clip.description.extras = PersistableBundle().apply {
            putBoolean(ClipDescription.EXTRA_IS_SENSITIVE, true)
        }
    }
    cm.setPrimaryClip(clip)
}

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}
