package com.daymark.companion.ui.pair

import android.os.Build
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.DiscoveredPc
import com.daymark.companion.domain.model.PairingQrPayload
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.HostDiscoverySkeleton
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.MinimalTopHeader
import com.daymark.companion.ui.components.StatusDot
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json

object PairingQrParser {
    private val json = Json { ignoreUnknownKeys = true }

    fun parse(raw: String): PairingQrPayload? {
        val text = raw.trim()
        if (!text.startsWith("{")) return null
        return runCatching {
            val p = json.decodeFromString<PairingQrPayload>(text)
            if (p.host.isNotBlank() && p.code.length == 6 && p.port in 1..65535) p else null
        }.getOrNull()
    }
}

@Composable
fun PairingScreen(
    repository: CompanionRepository,
    canGoBack: Boolean,
    onPaired: () -> Unit,
    onBack: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current

    var discovered by remember { mutableStateOf<List<DiscoveredPc>>(emptyList()) }
    var scanningLan by remember { mutableStateOf(false) }
    var showQrScanner by remember { mutableStateOf(false) }

    var host by remember { mutableStateOf("") }
    var port by remember { mutableStateOf("18689") }
    var code by remember { mutableStateOf("") }
    var deviceName by remember { mutableStateOf(Build.MODEL ?: "Android 手机") }

    var pairing by remember { mutableStateOf(false) }
    var errorMsg by remember { mutableStateOf("") }

    fun scanLan() {
        scope.launch {
            scanningLan = true
            discovered = repository.discoverPcs()
            if (host.isBlank() && discovered.isNotEmpty()) {
                host = discovered.first().ip
                port = discovered.first().port.toString()
            }
            scanningLan = false
        }
    }

    fun submitPair(targetHost: String, targetPort: Int, targetCode: String) {
        if (targetHost.isBlank()) {
            errorMsg = "请先选择电脑或填写局域网 IP"
            return
        }
        if (targetCode.trim().length != 6) {
            errorMsg = "请输入电脑端显示的 6 位数字配对码"
            return
        }
        scope.launch {
            pairing = true
            errorMsg = ""
            when (
                val res = repository.pairAndSave(
                    host = targetHost.trim(),
                    port = targetPort,
                    code = targetCode.trim(),
                    deviceName = deviceName.trim(),
                    deviceModel = "${Build.MANUFACTURER} ${Build.MODEL}",
                )
            ) {
                is AppResult.Success -> onPaired()
                is AppResult.Failure -> errorMsg = res.message
            }
            pairing = false
        }
    }

    LaunchedEffect(Unit) { scanLan() }

    val fieldColors = OutlinedTextFieldDefaults.colors(
        unfocusedContainerColor = MaterialTheme.colorScheme.background,
        focusedContainerColor = MaterialTheme.colorScheme.background,
        unfocusedBorderColor = Color.Transparent,
        focusedBorderColor = sem.inkPrimary,
    )

    Scaffold(containerColor = MaterialTheme.colorScheme.background) { _ ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .statusBarsPadding()
                .navigationBarsPadding()
                .imePadding(),
            contentPadding = PaddingValues(bottom = 32.dp),
        ) {
            item {
                if (canGoBack) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 6.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        IconButton(onClick = onBack, modifier = Modifier.size(48.dp)) {
                            Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "返回", tint = sem.inkPrimary)
                        }
                        Text("配对电脑", style = MaterialTheme.typography.headlineMedium, color = sem.inkPrimary)
                    }
                } else {
                    MinimalTopHeader(
                        title = "配对电脑",
                        subtitle = "一次配对永久免扫 · 局域网直连不经云端",
                    )
                }
            }

            // 扫码入口卡片
            item {
                Spacer(modifier = Modifier.height(6.dp))
                GroupedListCard {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { showQrScanner = true }
                            .padding(horizontal = 16.dp, vertical = 15.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        IconSquircle(
                            icon = Icons.Outlined.QrCodeScanner,
                            tint = sem.linkBlue,
                            containerColor = sem.linkBlueSoft,
                            size = 40.dp,
                            iconSize = 21.dp,
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text("扫描电脑端二维码", style = MaterialTheme.typography.titleMedium, color = sem.inkPrimary)
                            Text(
                                "电脑端「手机传文件 → App 永久配对」",
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.inkSecondary,
                            )
                        }
                        Icon(Icons.AutoMirrored.Rounded.KeyboardArrowRight, contentDescription = null, tint = sem.inkTertiary)
                    }
                }
            }

            // 附近电脑
            item {
                MinimalSectionTitle(
                    title = "附近电脑",
                    count = discovered.size,
                    trailing = {
                        IconButton(onClick = { scanLan() }, enabled = !scanningLan, modifier = Modifier.size(40.dp)) {
                            if (scanningLan) {
                                CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 1.8.dp)
                            } else {
                                Icon(Icons.Rounded.Refresh, contentDescription = "重新探测", tint = sem.inkSecondary, modifier = Modifier.size(19.dp))
                            }
                        }
                    },
                )
                GroupedListCard {
                    if (discovered.isEmpty()) {
                        if (scanningLan) {
                            HostDiscoverySkeleton(rowCount = 2)
                        } else {
                            Text(
                                text = "暂未探测到电脑，可在下方手动填写 IP 与 6 位配对码",
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.inkSecondary,
                                modifier = Modifier.padding(horizontal = 16.dp, vertical = 16.dp),
                            )
                        }
                    } else {
                        discovered.forEachIndexed { idx, pc ->
                            if (idx > 0) HairlineDivider(startIndent = 40.dp)
                            val selected = host == pc.ip && port == pc.port.toString()
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .clickable {
                                        host = pc.ip
                                        port = pc.port.toString()
                                        errorMsg = ""
                                    }
                                    .padding(horizontal = 16.dp, vertical = 14.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                StatusDot(color = sem.onlineGreen)
                                Spacer(modifier = Modifier.width(14.dp))
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(pc.pcName, style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium), color = sem.inkPrimary)
                                    Text(
                                        "${pc.ip}:${pc.port}${if (pc.version.isNotBlank()) " · v${pc.version}" else ""}",
                                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                        color = sem.inkSecondary,
                                    )
                                }
                                if (selected) {
                                    Icon(Icons.Rounded.Check, contentDescription = "已选中", tint = sem.linkBlue, modifier = Modifier.size(20.dp))
                                }
                            }
                        }
                    }
                }
            }

            // 手动配对表单卡片
            item {
                MinimalSectionTitle(title = "手动配对")
                GroupedListCard {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            OutlinedTextField(
                                value = host,
                                onValueChange = {
                                    host = it
                                    errorMsg = ""
                                },
                                placeholder = { Text("192.168.1.84") },
                                label = { Text("电脑 IP") },
                                singleLine = true,
                                shape = RoundedCornerShape(12.dp),
                                colors = fieldColors,
                                modifier = Modifier.weight(1.7f),
                            )
                            OutlinedTextField(
                                value = port,
                                onValueChange = {
                                    port = it.filter { ch -> ch.isDigit() }.take(5)
                                    errorMsg = ""
                                },
                                label = { Text("端口") },
                                singleLine = true,
                                shape = RoundedCornerShape(12.dp),
                                colors = fieldColors,
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.weight(1f),
                            )
                        }

                        OutlinedTextField(
                            value = code,
                            onValueChange = {
                                code = it.filter { ch -> ch.isDigit() }.take(6)
                                errorMsg = ""
                            },
                            label = { Text("6 位配对码") },
                            placeholder = { Text("输入电脑端显示的 6 位数字") },
                            singleLine = true,
                            shape = RoundedCornerShape(12.dp),
                            colors = fieldColors,
                            textStyle = MaterialTheme.typography.titleLarge.copy(
                                letterSpacing = 4.sp,
                                fontFeatureSettings = "tnum",
                            ),
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.fillMaxWidth(),
                        )

                        OutlinedTextField(
                            value = deviceName,
                            onValueChange = { deviceName = it.take(40) },
                            label = { Text("本机名称") },
                            singleLine = true,
                            shape = RoundedCornerShape(12.dp),
                            colors = fieldColors,
                            modifier = Modifier.fillMaxWidth(),
                        )

                        if (errorMsg.isNotBlank()) {
                            Text(
                                text = errorMsg,
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.offlineRed,
                                modifier = Modifier.padding(horizontal = 4.dp),
                            )
                        }

                        Spacer(modifier = Modifier.height(2.dp))

                        Button(
                            onClick = { submitPair(host, port.toIntOrNull() ?: 18689, code) },
                            enabled = !pairing,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(48.dp),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = sem.inkPrimary,
                                contentColor = MaterialTheme.colorScheme.background,
                            ),
                        ) {
                            if (pairing) {
                                CircularProgressIndicator(
                                    modifier = Modifier.size(18.dp),
                                    strokeWidth = 2.dp,
                                    color = MaterialTheme.colorScheme.background,
                                )
                                Spacer(modifier = Modifier.width(8.dp))
                            }
                            Text(if (pairing) "正在配对…" else "完成配对", style = MaterialTheme.typography.labelLarge)
                        }
                    }
                }
            }
        }
    }

    if (showQrScanner) {
        QrScannerDialog(
            title = "扫描电脑配对二维码",
            hint = "对准电脑端「手机传文件 → App 永久配对」中的二维码",
            onResult = { raw ->
                showQrScanner = false
                val parsed = PairingQrParser.parse(raw)
                if (parsed != null) {
                    host = parsed.host
                    port = parsed.port.toString()
                    code = parsed.code
                    submitPair(parsed.host, parsed.port, parsed.code)
                } else {
                    errorMsg = "未识别为日迹伴侣配对二维码，请确认电脑端处于「App 永久配对」标签"
                }
            },
            onDismiss = { showQrScanner = false },
        )
    }
}
