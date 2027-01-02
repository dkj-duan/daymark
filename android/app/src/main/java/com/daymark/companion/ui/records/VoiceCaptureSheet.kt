package com.daymark.companion.ui.records

import android.app.Activity
import android.content.Intent
import android.speech.RecognizerIntent
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.VoiceTriageResult
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.IosSwitch
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.launch

private val VOICE_TARGETS = listOf(
    "auto" to "自动识别",
    "todo" to "待办",
    "daily" to "日报",
    "inbox" to "收件箱",
    "note" to "笔记",
)

/**
 * M14：语音速记 + 规则/AI 智能分流弹窗
 * - 调用系统语音识别快速转文字，亦支持输入法语音键或直接打字；
 * - 支持「智能识别预览」查看推荐归类与标题，或一键「智能分流并存入」直达待办/日报/收件箱/笔记。
 */
@Composable
fun VoiceCaptureSheet(
    repository: CompanionRepository,
    onDismiss: () -> Unit,
    onCommitted: (target: String, message: String) -> Unit,
    onNotify: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()

    var rawText by remember { mutableStateOf("") }
    var useAi by remember { mutableStateOf(true) }
    var selectedTarget by remember { mutableStateOf("auto") }
    var editedTitle by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf<VoiceTriageResult?>(null) }
    var previewLoading by remember { mutableStateOf(false) }
    var committing by remember { mutableStateOf(false) }

    val speechLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            val spoken = res.data
                ?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
                ?.firstOrNull()
                ?.trim()
                .orEmpty()
            if (spoken.isNotBlank()) {
                rawText = if (rawText.isBlank()) spoken else "${rawText.trimEnd()} $spoken"
                preview = null
            }
        }
    }

    fun launchSystemSpeech() {
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")
            putExtra(RecognizerIntent.EXTRA_PROMPT, "说出待办、日报进展或灵感，自动归类")
        }
        runCatching {
            speechLauncher.launch(intent)
        }.onFailure {
            onNotify("当前设备未安装系统语音识别，可直接打字或使用输入法麦克风")
        }
    }

    fun runPreview() {
        val txt = rawText.trim()
        if (txt.isEmpty() || previewLoading || committing) return
        scope.launch {
            previewLoading = true
            when (val r = repository.voiceTriagePreview(txt, useAi = useAi)) {
                is AppResult.Success -> {
                    preview = r.data
                    selectedTarget = r.data.target
                    editedTitle = r.data.title
                }
                is AppResult.Failure -> onNotify(r.message)
            }
            previewLoading = false
        }
    }

    fun runCommit() {
        val txt = rawText.trim()
        if (txt.isEmpty() || committing) return
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        scope.launch {
            committing = true
            val res = repository.voiceTriageCommit(
                text = txt,
                target = selectedTarget,
                title = editedTitle.trim(),
                content = preview?.content?.takeIf { it.isNotBlank() } ?: txt,
                tags = preview?.tags.orEmpty(),
                priority = preview?.priority,
                useAi = useAi,
            )
            committing = false
            when (res) {
                is AppResult.Success -> {
                    val msg = res.data.message.ifBlank { "已存入电脑" }
                    onCommitted(res.data.target, msg)
                }
                is AppResult.Failure -> onNotify(res.message)
            }
        }
    }

    DaymarkSheetScaffold(
        title = "语音速记",
        subtitle = "说话或输入后智能归入待办、日报、收件箱或笔记",
        onDismiss = onDismiss,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // 系统语音录入大按钮
            Surface(
                onClick = ::launchSystemSpeech,
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = MaterialTheme.colorScheme.background,
                border = BorderStroke(0.5.dp, sem.subtleStroke),
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(40.dp)
                            .clip(CircleShape)
                            .background(sem.inkPrimary),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Mic,
                            contentDescription = "开始语音输入",
                            tint = MaterialTheme.colorScheme.background,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "点击开始说话",
                            style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                            color = sem.inkPrimary,
                        )
                        Text(
                            text = "支持连续追加口述，也可直接在下方编辑文字",
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                        )
                    }
                }
            }

            // 速记正文输入框
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(14.dp),
                color = MaterialTheme.colorScheme.background,
                border = BorderStroke(0.5.dp, sem.subtleStroke),
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 96.dp, max = 180.dp)
                        .padding(14.dp),
                ) {
                    if (rawText.isEmpty()) {
                        Text(
                            text = "例如：「提醒我明早十点复盘上线清单」或「今天完成了手机端 2FA 动态码开发」…",
                            style = MaterialTheme.typography.bodyMedium,
                            color = sem.inkTertiary,
                        )
                    }
                    BasicTextField(
                        value = rawText,
                        onValueChange = {
                            rawText = it
                            if (preview != null) preview = null
                        },
                        textStyle = MaterialTheme.typography.bodyMedium.copy(color = sem.inkPrimary),
                        cursorBrush = SolidColor(sem.inkPrimary),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }

            // 目标归类选择条
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                VOICE_TARGETS.forEach { (key, label) ->
                    val active = selectedTarget == key
                    Surface(
                        onClick = {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            selectedTarget = key
                        },
                        modifier = Modifier.weight(1f),
                        shape = RoundedCornerShape(10.dp),
                        color = if (active) sem.inkPrimary else MaterialTheme.colorScheme.background,
                        border = if (active) null else BorderStroke(0.5.dp, sem.subtleStroke),
                    ) {
                        Box(
                            modifier = Modifier.padding(vertical = 8.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = label,
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = if (active) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                                color = if (active) MaterialTheme.colorScheme.background else sem.inkSecondary,
                                maxLines = 1,
                            )
                        }
                    }
                }
            }

            // AI 分流预览结果卡片
            AnimatedVisibility(visible = preview != null) {
                preview?.let { p ->
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        color = sem.linkBlueSoft,
                    ) {
                        Column(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.AutoAwesome,
                                    contentDescription = null,
                                    tint = sem.linkBlue,
                                    modifier = Modifier.size(15.dp),
                                )
                                Text(
                                    text = if (p.engine == "ai") "AI 推荐归类" else "本机规则推荐",
                                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = sem.linkBlue,
                                )
                                Text(
                                    text = "· ${VOICE_TARGETS.firstOrNull { it.first == p.target }?.second ?: p.target}",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = sem.inkPrimary,
                                )
                            }
                            if (p.reason.isNotBlank()) {
                                Text(
                                    text = p.reason,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = sem.inkSecondary,
                                )
                            }
                            Surface(
                                modifier = Modifier.fillMaxWidth(),
                                shape = RoundedCornerShape(10.dp),
                                color = sem.cardSurface,
                            ) {
                                BasicTextField(
                                    value = editedTitle,
                                    onValueChange = { editedTitle = it },
                                    singleLine = true,
                                    textStyle = MaterialTheme.typography.bodySmall.copy(
                                        color = sem.inkPrimary,
                                        fontWeight = FontWeight.Medium,
                                    ),
                                    cursorBrush = SolidColor(sem.inkPrimary),
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(horizontal = 10.dp, vertical = 8.dp),
                                )
                            }
                        }
                    }
                }
            }

            // AI 辅助开关行
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = "优先使用电脑 AI 语义分流",
                        style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                        color = sem.inkPrimary,
                    )
                    Text(
                        text = "未配 Key 或关闭时秒级回落本机关键词规则",
                        style = MaterialTheme.typography.bodySmall,
                        color = sem.inkSecondary,
                    )
                }
                IosSwitch(checked = useAi, onCheckedChange = { useAi = it })
            }

            // 底部双操作按钮：先预览 / 直接存入
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Surface(
                    onClick = ::runPreview,
                    enabled = rawText.isNotBlank() && !previewLoading && !committing,
                    modifier = Modifier
                        .weight(1f)
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    color = sem.iconWell,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.Center,
                    ) {
                        if (previewLoading) {
                            CircularProgressIndicator(modifier = Modifier.size(16.dp), strokeWidth = 2.dp)
                            Spacer(modifier = Modifier.width(6.dp))
                        }
                        Text(
                            text = if (previewLoading) "识别中…" else "先看分流建议",
                            style = MaterialTheme.typography.labelLarge,
                            color = if (rawText.isNotBlank()) sem.inkPrimary else sem.inkTertiary,
                        )
                    }
                }

                Button(
                    onClick = ::runCommit,
                    enabled = rawText.isNotBlank() && !committing,
                    modifier = Modifier
                        .weight(1.25f)
                        .height(48.dp),
                    shape = RoundedCornerShape(13.dp),
                    colors = ButtonDefaults.buttonColors(
                        containerColor = sem.inkPrimary,
                        contentColor = MaterialTheme.colorScheme.background,
                    ),
                ) {
                    if (committing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(16.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.background,
                        )
                        Spacer(modifier = Modifier.width(6.dp))
                    }
                    val targetName = VOICE_TARGETS.firstOrNull { it.first == selectedTarget }?.second ?: "电脑"
                    Text(
                        text = if (selectedTarget == "auto") "智能分流并存入" else "存入$targetName",
                        style = MaterialTheme.typography.labelLarge,
                    )
                }
            }
        }
    }
}
