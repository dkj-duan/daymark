package com.daymark.companion.ui.records

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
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
import androidx.compose.material.icons.automirrored.outlined.Article
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.EditNote
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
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
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.VoiceTriageResult
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.ui.theme.LocalReducedMotion
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.Locale

private data class VoiceTargetMeta(
    val key: String,
    val label: String,
    val icon: ImageVector,
)

private val VOICE_TARGETS = listOf(
    VoiceTargetMeta("auto", "自动", Icons.Outlined.AutoAwesome),
    VoiceTargetMeta("todo", "待办", Icons.Outlined.CheckCircle),
    VoiceTargetMeta("daily", "日报", Icons.Outlined.EditNote),
    VoiceTargetMeta("inbox", "收件箱", Icons.Outlined.Inbox),
    VoiceTargetMeta("note", "笔记", Icons.AutoMirrored.Outlined.Article),
)

private enum class VoiceListenState { IDLE, LISTENING, FINALIZING }

/**
 * M14：语音速记 + 规则/AI 智能分流：
 * - 使用 Android 无头 SpeechRecognizer + 原生悬浮胶囊语音条（× | 实时声波点阵 | 正在聆听... | 0:00 | ✓），
 *   彻底摒弃丑陋的系统居中弹窗；
 * - 实时流式上屏 partial results，说完自动预判归类并一键存入。
 */
@Composable
fun VoiceCaptureSheet(
    repository: CompanionRepository,
    initialTarget: String = "auto",
    onDismiss: () -> Unit,
    onCommitted: (target: String, message: String) -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val scope = rememberCoroutineScope()

    var rawText by remember { mutableStateOf("") }
    var useAi by remember { mutableStateOf(true) }
    var selectedTarget by remember { mutableStateOf(initialTarget) }
    var editedTitle by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf<VoiceTriageResult?>(null) }
    var previewLoading by remember { mutableStateOf(false) }
    var committing by remember { mutableStateOf(false) }

    // ---- 无头 SpeechRecognizer 内联录音状态 ----
    var listenState by remember { mutableStateOf(VoiceListenState.IDLE) }
    var livePartial by remember { mutableStateOf("") }
    var elapsedSec by remember { mutableIntStateOf(0) }
    var rmsLevels by remember { mutableStateOf(List(10) { 0.12f }) }
    var recognizer by remember { mutableStateOf<SpeechRecognizer?>(null) }
    var finalizeFallbackJob by remember { mutableStateOf<Job?>(null) }

    fun runPreview(textOverride: String = rawText) {
        val txt = textOverride.trim()
        if (txt.isEmpty() || previewLoading || committing) return
        scope.launch {
            previewLoading = true
            when (val r = repository.voiceTriagePreview(txt, useAi = useAi)) {
                is AppResult.Success -> {
                    preview = r.data
                    if (selectedTarget == "auto") {
                        selectedTarget = r.data.target
                    }
                    editedTitle = r.data.title
                }
                is AppResult.Failure -> onNotify(r.message)
            }
            previewLoading = false
        }
    }

    fun releaseRecognizer() {
        finalizeFallbackJob?.cancel()
        finalizeFallbackJob = null
        runCatching { recognizer?.cancel() }
        runCatching { recognizer?.destroy() }
        recognizer = null
    }

    fun commitSpokenText(spoken: String) {
        val clean = spoken.trim()
        listenState = VoiceListenState.IDLE
        livePartial = ""
        elapsedSec = 0
        rmsLevels = List(10) { 0.12f }
        releaseRecognizer()
        if (clean.isNotBlank()) {
            val merged = if (rawText.isBlank()) clean else "${rawText.trimEnd()} $clean"
            rawText = merged
            preview = null
            if (selectedTarget == "auto") {
                runPreview(merged)
            }
        }
    }

    fun cancelListening() {
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        listenState = VoiceListenState.IDLE
        livePartial = ""
        elapsedSec = 0
        rmsLevels = List(10) { 0.12f }
        releaseRecognizer()
    }

    fun finishListening() {
        if (listenState != VoiceListenState.LISTENING) return
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        listenState = VoiceListenState.FINALIZING
        runCatching { recognizer?.stopListening() }
        finalizeFallbackJob?.cancel()
        finalizeFallbackJob = scope.launch {
            delay(850L)
            if (listenState == VoiceListenState.FINALIZING) {
                val pending = livePartial.trim()
                commitSpokenText(pending)
                if (pending.isEmpty()) {
                    onNotify("未识别到语音内容，可重试或直接输入")
                }
            }
        }
    }

    fun startInlineListening() {
        if (listenState != VoiceListenState.IDLE) return
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            onNotify("当前设备未启用系统语音识别服务，可直接输入或使用输入法语音键")
            return
        }
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        releaseRecognizer()
        livePartial = ""
        elapsedSec = 0
        rmsLevels = List(10) { 0.14f }
        listenState = VoiceListenState.LISTENING

        val sr = runCatching { SpeechRecognizer.createSpeechRecognizer(context) }.getOrNull()
        if (sr == null) {
            listenState = VoiceListenState.IDLE
            onNotify("无法初始化语音识别引擎")
            return
        }
        recognizer = sr
        sr.setRecognitionListener(object : RecognitionListener {
            override fun onReadyForSpeech(params: Bundle?) {
                if (listenState == VoiceListenState.IDLE) {
                    listenState = VoiceListenState.LISTENING
                }
            }

            override fun onBeginningOfSpeech() {}

            override fun onRmsChanged(rmsdB: Float) {
                // 常规环境 rmsdB 约 -2..10，归一到 0.1..1.0 并左移滚动形成灵动声波点阵
                val norm = ((rmsdB + 2f) / 11f).coerceIn(0.10f, 1.0f)
                val prev = rmsLevels
                rmsLevels = prev.drop(1) + norm
            }

            override fun onBufferReceived(buffer: ByteArray?) {}

            override fun onEndOfSpeech() {
                if (listenState == VoiceListenState.LISTENING) {
                    listenState = VoiceListenState.FINALIZING
                }
            }

            override fun onError(error: Int) {
                if (listenState == VoiceListenState.IDLE) return
                val fallback = livePartial.trim()
                if (fallback.isNotBlank()) {
                    commitSpokenText(fallback)
                    return
                }
                listenState = VoiceListenState.IDLE
                livePartial = ""
                elapsedSec = 0
                rmsLevels = List(10) { 0.12f }
                releaseRecognizer()
                val msg = when (error) {
                    SpeechRecognizer.ERROR_AUDIO -> "麦克风录音异常，请检查权限"
                    SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "请授予麦克风权限后重试"
                    SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "语音识别网络超时，请检查网络"
                    SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "未检测到人声，可再试一次"
                    SpeechRecognizer.ERROR_RECOGNIZER_BUSY -> "语音服务忙碌，请稍后再试"
                    else -> "语音识别暂不可用，可直接键盘输入"
                }
                onNotify(msg)
            }

            override fun onResults(results: Bundle?) {
                val text = results
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    ?.trim()
                    .orEmpty()
                commitSpokenText(text.ifBlank { livePartial })
            }

            override fun onPartialResults(partialResults: Bundle?) {
                val partial = partialResults
                    ?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    ?.firstOrNull()
                    ?.trim()
                    .orEmpty()
                if (partial.isNotBlank()) {
                    livePartial = partial
                }
            }

            override fun onEvent(eventType: Int, params: Bundle?) {}
        })

        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN")
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, "zh-CN")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_CALLING_PACKAGE, context.packageName)
        }
        runCatching {
            sr.startListening(intent)
        }.onFailure {
            cancelListening()
            onNotify("无法启动语音聆听，可直接输入或使用输入法语音键")
        }
    }

    val audioPermLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            startInlineListening()
        } else {
            onNotify("需要麦克风权限才能使用内联语音聆听")
        }
    }

    fun triggerVoiceCapture() {
        val hasPerm = ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.RECORD_AUDIO,
        ) == PackageManager.PERMISSION_GRANTED
        if (hasPerm) {
            startInlineListening()
        } else {
            audioPermLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    // 计时器：聆听中每秒递增 0:00 → 0:01 ...
    LaunchedEffect(listenState) {
        if (listenState == VoiceListenState.LISTENING) {
            elapsedSec = 0
            while (isActive && listenState == VoiceListenState.LISTENING) {
                delay(1000L)
                elapsedSec += 1
            }
        }
    }

    // 退出 Sheet 时确保释放 SpeechRecognizer，不占麦克风
    DisposableEffect(Unit) {
        onDispose { releaseRecognizer() }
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
        subtitle = "说完自动归入待办、日报、收件箱或笔记",
        onDismiss = {
            cancelListening()
            onDismiss()
        },
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState()),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            // 1. 顶部清爽可编辑速记画布（聆听时流式展示实时转写预览）
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
                border = BorderStroke(
                    width = if (listenState != VoiceListenState.IDLE) 1.dp else 0.5.dp,
                    color = if (listenState != VoiceListenState.IDLE) sem.inkPrimary.copy(alpha = 0.25f) else sem.subtleStroke,
                ),
            ) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 14.dp, vertical = 12.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(min = 92.dp, max = 164.dp),
                    ) {
                        if (rawText.isEmpty() && livePartial.isEmpty()) {
                            Text(
                                text = if (listenState != VoiceListenState.IDLE) {
                                    "请直接说话，文字会实时出现在这里…"
                                } else {
                                    "轻按下方麦克风开始说话，或直接输入…\n例如：「提醒我明早十点复盘上线清单」"
                                },
                                style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp),
                                color = sem.inkTertiary,
                            )
                        }
                        if (listenState != VoiceListenState.IDLE && livePartial.isNotBlank()) {
                            val display = if (rawText.isBlank()) livePartial else "${rawText.trimEnd()} $livePartial"
                            Text(
                                text = display,
                                style = MaterialTheme.typography.bodyLarge.copy(lineHeight = 23.sp),
                                color = sem.inkPrimary,
                                modifier = Modifier.fillMaxWidth(),
                            )
                        } else {
                            BasicTextField(
                                value = rawText,
                                onValueChange = {
                                    rawText = it
                                    if (preview != null) preview = null
                                },
                                textStyle = MaterialTheme.typography.bodyLarge.copy(
                                    color = sem.inkPrimary,
                                    lineHeight = 23.sp,
                                ),
                                cursorBrush = SolidColor(sem.inkPrimary),
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                    }
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        // 紧凑 AI 分流切换胶囊
                        Surface(
                            onClick = {
                                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                useAi = !useAi
                            },
                            shape = CircleShape,
                            color = if (useAi) sem.linkBlueSoft else sem.iconWell,
                        ) {
                            Row(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.AutoAwesome,
                                    contentDescription = null,
                                    tint = if (useAi) sem.linkBlue else sem.inkTertiary,
                                    modifier = Modifier.size(13.dp),
                                )
                                Text(
                                    text = if (useAi) "AI 智能分流" else "本机关键词规则",
                                    style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                                    color = if (useAi) sem.linkBlue else sem.inkSecondary,
                                )
                            }
                        }

                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            if (rawText.isNotEmpty() && listenState == VoiceListenState.IDLE) {
                                Text(
                                    text = "${rawText.trim().length} 字",
                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                    color = sem.inkTertiary,
                                )
                                Box(
                                    modifier = Modifier
                                        .size(24.dp)
                                        .clip(CircleShape)
                                        .background(sem.iconWell)
                                        .clickable {
                                            rawText = ""
                                            preview = null
                                            editedTitle = ""
                                        },
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        imageVector = Icons.Rounded.Close,
                                        contentDescription = "清空",
                                        tint = sem.inkSecondary,
                                        modifier = Modifier.size(13.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }

            // 2. 带图标的 5 目标归类胶囊条
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                VOICE_TARGETS.forEach { meta ->
                    val active = selectedTarget == meta.key
                    Surface(
                        onClick = {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            selectedTarget = meta.key
                        },
                        modifier = Modifier.weight(1f),
                        shape = CircleShape,
                        color = if (active) sem.inkPrimary else MaterialTheme.colorScheme.background,
                        border = if (active) null else BorderStroke(0.5.dp, sem.subtleStroke),
                    ) {
                        Row(
                            modifier = Modifier.padding(vertical = 8.dp, horizontal = 4.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.Center,
                        ) {
                            Icon(
                                imageVector = meta.icon,
                                contentDescription = null,
                                tint = if (active) MaterialTheme.colorScheme.background else sem.inkTertiary,
                                modifier = Modifier.size(12.dp),
                            )
                            Spacer(modifier = Modifier.width(3.dp))
                            Text(
                                text = meta.label,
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

            // 3. 分流建议卡片
            AnimatedVisibility(visible = preview != null || previewLoading) {
                Surface(
                    modifier = Modifier.fillMaxWidth(),
                    shape = RoundedCornerShape(14.dp),
                    color = sem.linkBlueSoft,
                ) {
                    if (previewLoading && preview == null) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(14.dp),
                                strokeWidth = 1.8.dp,
                                color = sem.linkBlue,
                            )
                            Text(
                                text = "正在分析语义并推荐归类…",
                                style = MaterialTheme.typography.labelMedium,
                                color = sem.linkBlue,
                            )
                        }
                    } else {
                        preview?.let { p ->
                            Column(
                                modifier = Modifier.padding(horizontal = 14.dp, vertical = 11.dp),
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
                                        modifier = Modifier.size(14.dp),
                                    )
                                    Text(
                                        text = if (p.engine == "ai") "AI 建议" else "规则建议",
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                        color = sem.linkBlue,
                                    )
                                    Text(
                                        text = "→ ${VOICE_TARGETS.firstOrNull { it.key == p.target }?.label ?: p.target}",
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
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
            }

            // 4. 拇指区操作区：待机态（识别 / 麦克风球 / 存入） ↔ 聆听态（极简悬浮胶囊语音条）无缝形变
            Spacer(modifier = Modifier.height(2.dp))
            val isListening = listenState != VoiceListenState.IDLE
            AnimatedContent(
                targetState = isListening,
                transitionSpec = {
                    if (reduced) {
                        fadeIn(tween(0)) togetherWith fadeOut(tween(0))
                    } else {
                        (fadeIn(tween(190, easing = DaymarkMotion.EaseOut)) +
                            scaleIn(initialScale = 0.94f, animationSpec = tween(210, easing = DaymarkMotion.EaseOut)))
                            .togetherWith(
                                fadeOut(tween(130)) +
                                    scaleOut(targetScale = 0.95f, animationSpec = tween(130)),
                            )
                    }
                },
                label = "voiceDockMorph",
            ) { listening ->
                if (listening) {
                    // ---- 极简悬浮胶囊语音条（× | 动态点阵声波 | 正在聆听... | 0:00 | ✓）----
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 10.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        InlineListeningPill(
                            statusText = when {
                                listenState == VoiceListenState.FINALIZING -> "正在整理..."
                                livePartial.isNotBlank() -> livePartial
                                else -> "正在聆听..."
                            },
                            hasLiveText = livePartial.isNotBlank(),
                            elapsedSec = elapsedSec,
                            rmsLevels = rmsLevels,
                            finalizing = listenState == VoiceListenState.FINALIZING,
                            onCancel = ::cancelListening,
                            onConfirm = ::finishListening,
                        )
                    }
                } else {
                    val micInteraction = remember { MutableInteractionSource() }
                    val micPressed by micInteraction.collectIsPressedAsState()
                    val micScale by animateFloatAsState(
                        targetValue = if (micPressed && !reduced) 0.92f else 1f,
                        animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
                        label = "micOrbScale",
                    )
                    val haloTransition = rememberInfiniteTransition(label = "micHalo")
                    val haloScale by haloTransition.animateFloat(
                        initialValue = 1.0f,
                        targetValue = if (reduced || rawText.isNotBlank()) 1.0f else 1.14f,
                        animationSpec = infiniteRepeatable(tween(1400), RepeatMode.Reverse),
                        label = "micHaloScale",
                    )

                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        // 左侧：智能识别预览
                        Surface(
                            onClick = { runPreview() },
                            enabled = rawText.isNotBlank() && !previewLoading && !committing,
                            modifier = Modifier
                                .weight(1f)
                                .height(46.dp),
                            shape = CircleShape,
                            color = sem.iconWell,
                        ) {
                            Box(contentAlignment = Alignment.Center) {
                                Text(
                                    text = if (previewLoading) "识别中…" else "识别归类",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = if (rawText.isNotBlank()) sem.inkPrimary else sem.inkTertiary,
                                )
                            }
                        }

                        // 中央：拇指区触感麦克风大球
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Box(
                                modifier = Modifier.size(68.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                if (rawText.isBlank() && !reduced) {
                                    Box(
                                        modifier = Modifier
                                            .size(62.dp)
                                            .graphicsLayer {
                                                scaleX = haloScale
                                                scaleY = haloScale
                                            }
                                            .clip(CircleShape)
                                            .background(sem.inkPrimary.copy(alpha = 0.09f)),
                                    )
                                }
                                Surface(
                                    onClick = ::triggerVoiceCapture,
                                    interactionSource = micInteraction,
                                    modifier = Modifier
                                        .size(60.dp)
                                        .graphicsLayer {
                                            scaleX = micScale
                                            scaleY = micScale
                                        },
                                    shape = CircleShape,
                                    color = sem.inkPrimary,
                                    shadowElevation = 2.dp,
                                ) {
                                    Box(contentAlignment = Alignment.Center) {
                                        Icon(
                                            imageVector = Icons.Outlined.Mic,
                                            contentDescription = "点击说话",
                                            tint = MaterialTheme.colorScheme.background,
                                            modifier = Modifier.size(26.dp),
                                        )
                                    }
                                }
                            }
                            Text(
                                text = if (rawText.isBlank()) "点按说话" else "继续追加",
                                style = MaterialTheme.typography.labelSmall,
                                color = sem.inkSecondary,
                                modifier = Modifier.padding(top = 3.dp),
                            )
                        }

                        // 右侧：一键存入
                        val canCommit = rawText.isNotBlank() && !committing
                        val targetName = VOICE_TARGETS.firstOrNull { it.key == selectedTarget }?.label ?: "电脑"
                        Surface(
                            onClick = ::runCommit,
                            enabled = canCommit,
                            modifier = Modifier
                                .weight(1f)
                                .height(46.dp),
                            shape = CircleShape,
                            color = if (canCommit) sem.inkPrimary else sem.iconWell,
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.Center,
                            ) {
                                if (committing) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(15.dp),
                                        strokeWidth = 2.dp,
                                        color = MaterialTheme.colorScheme.background,
                                    )
                                } else {
                                    Icon(
                                        imageVector = Icons.AutoMirrored.Rounded.Send,
                                        contentDescription = null,
                                        tint = if (canCommit) MaterialTheme.colorScheme.background else sem.inkTertiary,
                                        modifier = Modifier.size(15.dp),
                                    )
                                    Spacer(modifier = Modifier.width(5.dp))
                                    Text(
                                        text = if (selectedTarget == "auto") "存入" else "存$targetName",
                                        style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.SemiBold),
                                        color = if (canCommit) MaterialTheme.colorScheme.background else sem.inkTertiary,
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

/**
 * 悬浮胶囊语音条（参照极简桌面/旗舰移动端交互）：
 * 左侧「×」取消 | 10 点动态声波点阵 | 「正在聆听...」或实时转写 | 等宽计时「0:00」 | 右侧实心圆「✓」完成。
 */
@Composable
fun InlineListeningPill(
    statusText: String,
    hasLiveText: Boolean,
    elapsedSec: Int,
    rmsLevels: List<Float>,
    finalizing: Boolean,
    onCancel: () -> Unit,
    onConfirm: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val reduced = LocalReducedMotion.current
    val timerText = remember(elapsedSec) {
        String.format(Locale.US, "%d:%02d", elapsedSec / 60, elapsedSec % 60)
    }

    // 轻柔的呼吸相位，让静音间隙也有细腻的生命力（而非死板的静态点）
    val idleTransition = rememberInfiniteTransition(label = "voicePillIdle")
    val idlePhase by idleTransition.animateFloat(
        initialValue = 0f,
        targetValue = 6.283185f,
        animationSpec = infiniteRepeatable(tween(1500), RepeatMode.Restart),
        label = "voiceIdlePhase",
    )

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .height(54.dp),
        shape = CircleShape,
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
        shadowElevation = 6.dp,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(start = 10.dp, end = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // 1. 左侧取消按钮（×）
            Box(
                modifier = Modifier
                    .size(34.dp)
                    .clip(CircleShape)
                    .clickable(onClick = onCancel),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = Icons.Rounded.Close,
                    contentDescription = "取消语音",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(18.dp),
                )
            }

            // 2. 实时声波点阵（••••••••••）
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(3.dp),
                modifier = Modifier.height(18.dp),
            ) {
                rmsLevels.forEachIndexed { idx, level ->
                    val waveBreath = if (reduced || finalizing) {
                        0f
                    } else {
                        ((kotlin.math.sin((idlePhase + idx * 0.55f).toDouble()).toFloat() + 1f) * 0.5f) * 0.14f
                    }
                    val targetHeight = (3.4f + (level.coerceIn(0.08f, 1f) + waveBreath) * 11.5f).coerceIn(3.4f, 16f).dp
                    val dotHeight by animateDpAsState(
                        targetValue = targetHeight,
                        animationSpec = spring(
                            dampingRatio = Spring.DampingRatioNoBouncy,
                            stiffness = Spring.StiffnessMedium,
                        ),
                        label = "voiceDot$idx",
                    )
                    Box(
                        modifier = Modifier
                            .width(3.4.dp)
                            .height(dotHeight)
                            .clip(CircleShape)
                            .background(sem.inkPrimary),
                    )
                }
            }

            // 3. 状态 / 实时转写文字
            Text(
                text = statusText,
                style = MaterialTheme.typography.bodyMedium,
                color = if (hasLiveText) sem.inkPrimary else sem.inkSecondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )

            // 4. 等宽计时器（0:00）
            Text(
                text = timerText,
                style = MaterialTheme.typography.labelLarge.copy(
                    fontFeatureSettings = "tnum",
                    fontWeight = FontWeight.Medium,
                ),
                color = sem.inkSecondary,
            )

            // 5. 右侧实心圆确认按钮（✓）
            Surface(
                onClick = onConfirm,
                enabled = !finalizing,
                shape = CircleShape,
                color = sem.inkPrimary,
                modifier = Modifier.size(36.dp),
            ) {
                Box(contentAlignment = Alignment.Center) {
                    if (finalizing) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(16.dp),
                            strokeWidth = 2.dp,
                            color = MaterialTheme.colorScheme.background,
                        )
                    } else {
                        Icon(
                            imageVector = Icons.Rounded.Check,
                            contentDescription = "完成语音",
                            tint = MaterialTheme.colorScheme.background,
                            modifier = Modifier.size(19.dp),
                        )
                    }
                }
            }
        }
    }
}
