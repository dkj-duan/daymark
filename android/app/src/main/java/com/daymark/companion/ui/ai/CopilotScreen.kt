package com.daymark.companion.ui.ai

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.MenuBook
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.AddComment
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.DeleteOutline
import androidx.compose.material.icons.outlined.ErrorOutline
import androidx.compose.material.icons.outlined.ExpandLess
import androidx.compose.material.icons.outlined.ExpandMore
import androidx.compose.material.icons.outlined.History
import androidx.compose.material.icons.outlined.Psychology
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AiChatMessage
import com.daymark.companion.domain.model.AiChatSession
import com.daymark.companion.domain.model.AiCitation
import com.daymark.companion.domain.model.AiProposal
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.ui.components.DaymarkConfirmSheet
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.MarkdownText
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.util.UUID

private val STARTER_PROMPTS = listOf(
    "今天做了哪些事？帮我总结并记入笔记",
    "我现在有哪些高优先级或逾期的待办？",
    "检查一下站点监控与证书到期情况",
    "回顾最近一周的开发日志与重点笔记",
)

private fun newSessionId(): String = "m_${UUID.randomUUID().toString().replace("-", "").take(12)}"

@Composable
fun CopilotScreen(
    repository: CompanionRepository,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val conn by repository.connection.collectAsState()
    val listState = rememberLazyListState()

    val cachedActive = remember { repository.getActiveAiSession() }
    val cachedList = remember { repository.getCachedAiSessions().orEmpty() }

    var sessionId by remember { mutableStateOf(cachedActive?.id ?: newSessionId()) }
    var sessionTitle by remember { mutableStateOf(cachedActive?.title ?: "新对话") }
    var sessionCreatedAt by remember { mutableStateOf(cachedActive?.createdAt ?: System.currentTimeMillis()) }
    var messages by remember { mutableStateOf(cachedActive?.messages.orEmpty()) }
    var historySessions by remember { mutableStateOf(cachedList) }
    var showHistorySheet by remember { mutableStateOf(false) }
    var loadingHistory by remember { mutableStateOf(false) }
    var pendingDeleteSession by remember { mutableStateOf<AiChatSession?>(null) }

    var draft by remember { mutableStateOf("") }
    var useHistory by remember { mutableStateOf(true) }
    var activeJobId by remember { mutableStateOf<String?>(null) }
    var pollJob by remember { mutableStateOf<Job?>(null) }
    var currentModel by remember {
        mutableStateOf(cachedActive?.messages?.lastOrNull { it.model.isNotBlank() }?.model.orEmpty())
    }
    var executingMsgId by remember { mutableStateOf<String?>(null) }
    var autoFollow by remember { mutableStateOf(true) }

    val isStreaming = activeJobId != null || messages.any { it.isStreaming }
    val density = LocalDensity.current
    val imeBottomPx = WindowInsets.ime.getBottom(density)
    val isAtBottom by remember {
        derivedStateOf {
            val info = listState.layoutInfo
            val total = info.totalItemsCount
            if (total == 0) true
            else (info.visibleItemsInfo.lastOrNull()?.index ?: 0) >= total - 2
        }
    }

    LaunchedEffect(listState.isScrollInProgress, isAtBottom) {
        if (listState.isScrollInProgress) {
            autoFollow = isAtBottom
        } else if (isAtBottom) {
            autoFollow = true
        }
    }

    suspend fun scrollToBottom(smooth: Boolean = false) {
        val total = listState.layoutInfo.totalItemsCount
        if (total <= 0) return
        val target = total - 1
        if (smooth) {
            listState.animateScrollToItem(target)
        } else {
            listState.scrollToItem(target)
        }
    }

    fun copyText(text: String) {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("daymark_ai", text))
        onNotify("已复制到剪贴板")
    }

    fun buildCurrentSession(msgs: List<AiChatMessage> = messages): AiChatSession {
        val firstQ = msgs.firstOrNull { it.role == "user" }?.content?.trim().orEmpty()
        val resolvedTitle = if (sessionTitle.isBlank() || sessionTitle == "新对话") {
            firstQ.take(28).ifBlank { "新对话" }
        } else {
            sessionTitle
        }
        return AiChatSession(
            id = sessionId,
            title = resolvedTitle,
            createdAt = sessionCreatedAt,
            updatedAt = System.currentTimeMillis(),
            messages = msgs,
        )
    }

    fun persistSession(msgs: List<AiChatMessage>) {
        if (msgs.isEmpty()) return
        val sess = buildCurrentSession(msgs)
        sessionTitle = sess.title
        repository.setActiveAiSession(sess)
        historySessions = listOf(sess) + historySessions.filterNot { it.id == sess.id }
        scope.launch {
            repository.saveAiSession(sess)
        }
    }

    fun loadSession(sess: AiChatSession) {
        pollJob?.cancel()
        pollJob = null
        activeJobId = null
        sessionId = sess.id
        sessionTitle = sess.title
        sessionCreatedAt = sess.createdAt
        messages = sess.messages
        currentModel = sess.messages.lastOrNull { it.model.isNotBlank() }?.model.orEmpty()
        repository.setActiveAiSession(sess)
    }

    fun startNewSession(notifyUser: Boolean = true) {
        pollJob?.cancel()
        pollJob = null
        activeJobId = null
        sessionId = newSessionId()
        sessionTitle = "新对话"
        sessionCreatedAt = System.currentTimeMillis()
        messages = emptyList()
        repository.setActiveAiSession(null)
        if (notifyUser) onNotify("已开启新对话")
    }

    fun refreshHistory(autoRestoreIfEmpty: Boolean = false) {
        scope.launch {
            loadingHistory = true
            when (val r = repository.fetchAiSessions()) {
                is AppResult.Success -> {
                    historySessions = r.data
                    if (autoRestoreIfEmpty && messages.isEmpty() && r.data.isNotEmpty()) {
                        loadSession(r.data.first())
                    }
                }
                is AppResult.Failure -> Unit
            }
            loadingHistory = false
        }
    }

    // 首次进入若尚未建立连接先刷新一次状态，再自动从电脑同步历史会话（无活跃会话时自动恢复最近一条）
    LaunchedEffect(Unit) {
        if (!conn.online) {
            repository.refreshStatus()
        }
        refreshHistory(autoRestoreIfEmpty = cachedActive == null)
    }

    fun updateAssistant(msgId: String, transform: (AiChatMessage) -> AiChatMessage): List<AiChatMessage> {
        val next = messages.map { if (it.id == msgId) transform(it) else it }
        messages = next
        return next
    }

    fun stopStreaming() {
        val jid = activeJobId
        pollJob?.cancel()
        pollJob = null
        activeJobId = null
        val next = messages.map { if (it.isStreaming) it.copy(isStreaming = false, activity = "") else it }
        messages = next
        persistSession(next)
        if (!jid.isNullOrBlank()) {
            scope.launch { repository.stopAi(jid) }
        }
    }

    fun executeProposals(msgId: String, selected: List<AiProposal>) {
        if (selected.isEmpty() || executingMsgId != null) return
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        executingMsgId = msgId
        scope.launch {
            when (val r = repository.executeAiActions(selected)) {
                is AppResult.Success -> {
                    val out = r.data
                    val updated = updateAssistant(msgId) { it.copy(execOutcome = out) }
                    persistSession(updated)
                    val firstDetail = out.results.firstOrNull { it.ok }?.let { "${it.title}（${it.detail}）" }
                    onNotify(
                        when {
                            out.executed == 1 && !firstDetail.isNullOrBlank() -> "已完成：$firstDetail"
                            out.executed > 0 -> "已执行 ${out.executed} / ${out.total} 项操作"
                            else -> out.results.firstOrNull()?.error?.ifBlank { "执行失败" } ?: "执行失败"
                        }
                    )
                }
                is AppResult.Failure -> onNotify(r.message)
            }
            executingMsgId = null
        }
    }

    fun sendQuestion(rawQuestion: String) {
        val q = rawQuestion.trim()
        if (q.isEmpty() || isStreaming) return
        haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        draft = ""

        val historyPairs = messages
            .filter { it.error.isBlank() && it.content.isNotBlank() }
            .takeLast(10)
            .map { it.role to it.content }

        val now = System.currentTimeMillis()
        if (messages.isEmpty()) {
            sessionCreatedAt = now
            sessionTitle = q.take(28)
        }

        val userMsg = AiChatMessage(
            id = "u_${UUID.randomUUID().toString().take(8)}",
            role = "user",
            content = q,
            createdAt = now,
        )
        val assistantId = "a_${UUID.randomUUID().toString().take(8)}"
        val assistantPlaceholder = AiChatMessage(
            id = assistantId,
            role = "assistant",
            content = "",
            activity = if (useHistory) "正在检索电脑 12 源知识库…" else "正在连接电脑端 AI…",
            isStreaming = true,
            createdAt = now,
        )
        messages = messages + userMsg + assistantPlaceholder
        autoFollow = true
        repository.setActiveAiSession(buildCurrentSession(messages))

        pollJob = scope.launch {
            when (val askRes = repository.askAi(question = q, history = historyPairs, useHistory = useHistory)) {
                is AppResult.Failure -> {
                    val updated = updateAssistant(assistantId) {
                        it.copy(
                            isStreaming = false,
                            activity = "",
                            error = askRes.message,
                        )
                    }
                    activeJobId = null
                    persistSession(updated)
                }
                is AppResult.Success -> {
                    val data = askRes.data
                    if (data.model.isNotBlank()) currentModel = data.model
                    if (data.noAiKey || data.jobId.isBlank()) {
                        val updated = updateAssistant(assistantId) {
                            it.copy(
                                isStreaming = false,
                                activity = "",
                                content = data.message.ifBlank { "电脑端暂未配置 AI 模型 Key。" },
                                citations = data.citations,
                                model = data.model,
                            )
                        }
                        activeJobId = null
                        persistSession(updated)
                        return@launch
                    }

                    activeJobId = data.jobId
                    val streamRes = repository.streamAiJob(data.jobId) { p ->
                        if (p.model.isNotBlank()) currentModel = p.model
                        updateAssistant(assistantId) {
                            it.copy(
                                content = p.text,
                                reasoning = p.reasoning,
                                activity = if (p.done) "" else p.activity.ifBlank { if (p.text.isBlank()) "正在思考…" else "" },
                                events = p.events,
                                citations = p.citations,
                                proposals = p.proposals,
                                model = p.model.ifBlank { it.model },
                                isStreaming = !p.done,
                                error = p.error,
                            )
                        }
                    }
                    when (streamRes) {
                        is AppResult.Success -> {
                            val p = streamRes.data
                            if (p.model.isNotBlank()) currentModel = p.model
                            val updated = updateAssistant(assistantId) {
                                it.copy(
                                    content = p.text,
                                    reasoning = p.reasoning,
                                    activity = "",
                                    events = p.events,
                                    citations = p.citations,
                                    proposals = p.proposals,
                                    model = p.model.ifBlank { it.model },
                                    isStreaming = false,
                                    error = p.error,
                                )
                            }
                            activeJobId = null
                            persistSession(updated)
                        }
                        is AppResult.Failure -> {
                            if (streamRes.code != "CANCELLED") {
                                val updated = updateAssistant(assistantId) {
                                    it.copy(
                                        isStreaming = false,
                                        activity = "",
                                        error = if (it.content.isBlank()) streamRes.message else "",
                                    )
                                }
                                activeJobId = null
                                persistSession(updated)
                            }
                        }
                    }
                }
            }
        }
    }

    // 1. 呼出/调节软键盘时，立即将聊天内容贴紧最新底部，绝不被键盘遮挡
    LaunchedEffect(imeBottomPx) {
        if (imeBottomPx > 0 && messages.isNotEmpty()) {
            autoFollow = true
            scrollToBottom(smooth = false)
        }
    }

    // 2. 流式输出（正文 / 思考过程 / 工具事件 / 审批卡片增长）或切会话时，只要处于自动跟随态即丝滑贴底
    val lastMsg = messages.lastOrNull()
    LaunchedEffect(
        sessionId,
        messages.size,
        lastMsg?.content?.length,
        lastMsg?.reasoning?.length,
        lastMsg?.events?.size,
        lastMsg?.proposals?.size,
        lastMsg?.activity,
        lastMsg?.isStreaming,
    ) {
        if (messages.isEmpty() || !autoFollow) return@LaunchedEffect
        scrollToBottom(smooth = false)
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(MaterialTheme.colorScheme.background)
            .statusBarsPadding()
            .navigationBarsPadding()
            .imePadding(),
    ) {
        // 顶部极简导航栏：返回 + 标题/模型 + 历史会话 + 新对话
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 6.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(
                onClick = {
                    if (messages.isNotEmpty()) repository.setActiveAiSession(buildCurrentSession())
                    onBack()
                },
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                )
            }
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = if (messages.isNotEmpty() && sessionTitle != "新对话") sessionTitle else "AI 知识库",
                    style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = when {
                        !conn.online -> "电脑离线，恢复连接后可提问"
                        currentModel.isNotBlank() -> "${conn.pcName} · $currentModel"
                        else -> "复用 ${conn.pcName.ifBlank { "电脑端" }} Copilot 与本地知识库"
                    },
                    style = MaterialTheme.typography.labelSmall,
                    color = if (conn.online) sem.inkSecondary else sem.warnAmber,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
            IconButton(
                onClick = {
                    showHistorySheet = true
                    refreshHistory(autoRestoreIfEmpty = false)
                },
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.History,
                    contentDescription = "历史会话",
                    tint = sem.inkPrimary,
                    modifier = Modifier.size(21.dp),
                )
            }
            IconButton(
                onClick = { startNewSession(notifyUser = true) },
                enabled = messages.isNotEmpty(),
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.AddComment,
                    contentDescription = "新对话",
                    tint = if (messages.isNotEmpty()) sem.inkPrimary else sem.inkTertiary,
                    modifier = Modifier.size(20.dp),
                )
            }
        }

        // 知识库检索模式切换胶囊条
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Surface(
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    useHistory = !useHistory
                },
                shape = RoundedCornerShape(99.dp),
                color = if (useHistory) sem.inkPrimary else sem.cardSurface,
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Outlined.MenuBook,
                        contentDescription = null,
                        tint = if (useHistory) MaterialTheme.colorScheme.background else sem.inkSecondary,
                        modifier = Modifier.size(14.dp),
                    )
                    Text(
                        text = if (useHistory) "已开启 12 源知识库检索" else "纯对话模式（不检索历史）",
                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                        color = if (useHistory) MaterialTheme.colorScheme.background else sem.inkSecondary,
                    )
                }
            }
            if (historySessions.isNotEmpty()) {
                Surface(
                    onClick = {
                        showHistorySheet = true
                        refreshHistory(autoRestoreIfEmpty = false)
                    },
                    shape = RoundedCornerShape(99.dp),
                    color = sem.cardSurface,
                ) {
                    Text(
                        text = "历史 ${historySessions.size}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkSecondary,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                }
            }
            if (!conn.permissions.ai && conn.online) {
                Surface(
                    shape = RoundedCornerShape(99.dp),
                    color = sem.warnAmberSoft,
                ) {
                    Text(
                        text = "未授权 AI",
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.warnAmber,
                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
                    )
                }
            }
        }

        // 对话主体 / 引导空态
        if (messages.isEmpty()) {
            LazyColumn(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                contentPadding = PaddingValues(horizontal = 20.dp, vertical = 28.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                item {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 14.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        IconSquircle(
                            icon = Icons.Outlined.AutoAwesome,
                            size = 52.dp,
                            iconSize = 24.dp,
                            tint = sem.inkPrimary,
                            containerColor = sem.cardSurface,
                        )
                        Text(
                            text = "随身问你的本地知识库",
                            style = MaterialTheme.typography.titleMedium,
                            color = sem.inkPrimary,
                        )
                        Text(
                            text = "复用电脑端 AI 与 12 源知识库，历史会话双端同步；支持总结并一键确认写入笔记、待办或日报。",
                            style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                            color = sem.inkSecondary,
                            textAlign = TextAlign.Center,
                            modifier = Modifier.padding(horizontal = 12.dp),
                        )
                    }
                }
                items(STARTER_PROMPTS) { prompt ->
                    Surface(
                        onClick = { sendQuestion(prompt) },
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp),
                        color = sem.cardSurface,
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 15.dp, vertical = 13.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = prompt,
                                style = MaterialTheme.typography.bodyMedium,
                                color = sem.inkPrimary,
                                modifier = Modifier.weight(1f),
                            )
                            Spacer(modifier = Modifier.width(8.dp))
                            Icon(
                                imageVector = Icons.AutoMirrored.Rounded.Send,
                                contentDescription = null,
                                tint = sem.inkTertiary,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                    }
                }
            }
        } else {
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
            ) {
                LazyColumn(
                    state = listState,
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    items(messages, key = { it.id }) { msg ->
                        if (msg.role == "user") {
                            UserMessageBubble(content = msg.content)
                        } else {
                            AssistantMessageCard(
                                msg = msg,
                                isExecuting = executingMsgId == msg.id,
                                onExecuteProposals = { selected -> executeProposals(msg.id, selected) },
                                onCopy = { copyText(it) },
                            )
                        }
                    }
                    // 底部锚点：确保超高流式回复与键盘弹出时始终滚到真正最底端
                    item(key = "chat-bottom-anchor") {
                        Spacer(modifier = Modifier.height(6.dp))
                    }
                }

                // 用户手动上滑阅读历史时显示轻盈「回到底部」胶囊
                androidx.compose.animation.AnimatedVisibility(
                    visible = !isAtBottom && messages.isNotEmpty(),
                    enter = fadeIn(),
                    exit = fadeOut(),
                    modifier = Modifier
                        .align(Alignment.BottomEnd)
                        .padding(end = 16.dp, bottom = 10.dp),
                ) {
                    Surface(
                        onClick = {
                            autoFollow = true
                            scope.launch { scrollToBottom(smooth = true) }
                        },
                        shape = CircleShape,
                        color = sem.cardSurface,
                        border = BorderStroke(0.5.dp, sem.subtleStroke),
                        shadowElevation = 2.dp,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 11.dp, vertical = 7.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(4.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.ArrowDownward,
                                contentDescription = "回到最新",
                                tint = sem.inkPrimary,
                                modifier = Modifier.size(14.dp),
                            )
                            Text(
                                text = if (isStreaming) "跟随输出" else "回到最新",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                                color = sem.inkPrimary,
                            )
                        }
                    }
                }
            }
        }

        // 底部提问输入条
        HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(sem.cardSurface)
                .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.Bottom,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Surface(
                modifier = Modifier.weight(1f),
                shape = RoundedCornerShape(20.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 15.dp, vertical = 11.dp),
                ) {
                    if (draft.isEmpty()) {
                        Text(
                            text = "问点什么（如：总结今天进展并记入笔记）",
                            style = MaterialTheme.typography.bodyMedium,
                            color = sem.inkTertiary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    BasicTextField(
                        value = draft,
                        onValueChange = { draft = it.take(1500) },
                        maxLines = 4,
                        textStyle = MaterialTheme.typography.bodyMedium.copy(
                            color = sem.inkPrimary,
                            lineHeight = 20.sp,
                        ),
                        cursorBrush = SolidColor(sem.inkPrimary),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                        keyboardActions = KeyboardActions(onSend = { sendQuestion(draft) }),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
            }

            if (isStreaming) {
                Surface(
                    onClick = { stopStreaming() },
                    modifier = Modifier.size(42.dp),
                    shape = CircleShape,
                    color = sem.offlineRedSoft,
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.Rounded.Stop,
                            contentDescription = "停止生成",
                            tint = sem.offlineRed,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                }
            } else {
                val canSend = draft.isNotBlank()
                Surface(
                    onClick = { if (canSend) sendQuestion(draft) },
                    modifier = Modifier.size(42.dp),
                    shape = CircleShape,
                    color = if (canSend) sem.inkPrimary else sem.iconWell,
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.Send,
                            contentDescription = "发送",
                            tint = if (canSend) MaterialTheme.colorScheme.background else sem.inkTertiary,
                            modifier = Modifier.size(18.dp),
                        )
                    }
                }
            }
        }
    }

    // ---- 历史会话抽屉（与电脑端 global_chat_sessions 双向同步） ----
    if (showHistorySheet) {
        AiHistorySessionsSheet(
            sessions = historySessions,
            activeSessionId = sessionId,
            loading = loadingHistory,
            onSelect = { sess ->
                showHistorySheet = false
                loadSession(sess)
            },
            onNewChat = {
                showHistorySheet = false
                startNewSession(notifyUser = false)
            },
            onRequestDelete = { sess ->
                showHistorySheet = false
                pendingDeleteSession = sess
            },
            onDismiss = { showHistorySheet = false },
        )
    }

    pendingDeleteSession?.let { target ->
        DaymarkConfirmSheet(
            icon = Icons.Outlined.DeleteOutline,
            title = "删除对话「${target.title}」？",
            message = "将同步从电脑端和手机端删除这条历史对话记录，删除后无法恢复。",
            confirmLabel = "删除对话",
            destructive = true,
            onConfirm = {
                pendingDeleteSession = null
                scope.launch {
                    val wasCurrent = target.id == sessionId
                    when (val r = repository.deleteAiSession(target.id)) {
                        is AppResult.Success -> {
                            historySessions = historySessions.filterNot { it.id == target.id }
                            if (wasCurrent) {
                                val next = historySessions.firstOrNull()
                                if (next != null) loadSession(next) else startNewSession(notifyUser = false)
                            }
                            onNotify("已删除历史对话")
                        }
                        is AppResult.Failure -> onNotify(r.message)
                    }
                }
            },
            onDismiss = { pendingDeleteSession = null },
        )
    }
}

@Composable
private fun AiHistorySessionsSheet(
    sessions: List<AiChatSession>,
    activeSessionId: String,
    loading: Boolean,
    onSelect: (AiChatSession) -> Unit,
    onNewChat: () -> Unit,
    onRequestDelete: (AiChatSession) -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    DaymarkSheetScaffold(
        title = "历史会话",
        subtitle = "与电脑端全局 AI 助手实时同步 · 共 ${sessions.size} 条",
        onDismiss = onDismiss,
    ) {
        Button(
            onClick = onNewChat,
            modifier = Modifier
                .fillMaxWidth()
                .height(44.dp),
            shape = RoundedCornerShape(12.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = sem.inkPrimary,
                contentColor = MaterialTheme.colorScheme.background,
            ),
        ) {
            Icon(Icons.Outlined.AddComment, contentDescription = null, modifier = Modifier.size(17.dp))
            Spacer(modifier = Modifier.width(8.dp))
            Text("开启新对话", style = MaterialTheme.typography.labelLarge)
        }

        Spacer(modifier = Modifier.height(12.dp))

        if (loading && sessions.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 28.dp),
                contentAlignment = Alignment.Center,
            ) {
                CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.dp, color = sem.inkPrimary)
            }
        } else if (sessions.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 28.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "暂无历史对话，发送消息后自动同步保存",
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkTertiary,
                )
            }
        } else {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    sessions.take(25).forEachIndexed { idx, sess ->
                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                        val isActive = sess.id == activeSessionId
                        val turnsCount = sess.messages.count { it.role == "user" }.coerceAtLeast(1)
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable { onSelect(sess) }
                                .padding(start = 16.dp, end = 6.dp, top = 12.dp, bottom = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(
                                        text = sess.title.ifBlank { "未命名对话" },
                                        style = MaterialTheme.typography.bodyMedium.copy(
                                            fontWeight = if (isActive) FontWeight.SemiBold else FontWeight.Medium,
                                        ),
                                        color = sem.inkPrimary,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                        modifier = Modifier.weight(1f, fill = false),
                                    )
                                    if (isActive) {
                                        Spacer(modifier = Modifier.width(6.dp))
                                        Icon(
                                            imageVector = Icons.Rounded.Check,
                                            contentDescription = "当前会话",
                                            tint = sem.linkBlue,
                                            modifier = Modifier.size(16.dp),
                                        )
                                    }
                                }
                                Text(
                                    text = buildString {
                                        append("$turnsCount 轮对话")
                                        if (sess.updatedAt > 0L) {
                                            append(" · ")
                                            append(Formatters.relativeTime(sess.updatedAt))
                                        }
                                    },
                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                    color = sem.inkTertiary,
                                )
                            }
                            IconButton(
                                onClick = { onRequestDelete(sess) },
                                modifier = Modifier.size(38.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.DeleteOutline,
                                    contentDescription = "删除会话",
                                    tint = sem.inkTertiary,
                                    modifier = Modifier.size(18.dp),
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun UserMessageBubble(content: String) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.End,
    ) {
        Surface(
            modifier = Modifier.widthIn(max = 290.dp),
            shape = RoundedCornerShape(topStart = 18.dp, topEnd = 18.dp, bottomStart = 18.dp, bottomEnd = 6.dp),
            color = sem.inkPrimary,
        ) {
            Text(
                text = content,
                style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 21.sp),
                color = MaterialTheme.colorScheme.background,
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
            )
        }
    }
}

@Composable
private fun AssistantMessageCard(
    msg: AiChatMessage,
    isExecuting: Boolean,
    onExecuteProposals: (List<AiProposal>) -> Unit,
    onCopy: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var showReasoning by remember(msg.id) { mutableStateOf(msg.isStreaming && msg.reasoning.isNotBlank() && msg.content.isBlank()) }
    var userToggledReasoning by remember(msg.id) { mutableStateOf(false) }
    var showCitations by remember(msg.id) { mutableStateOf(false) }

    // 思考中自动展开流式思考内容，正文开始流式输出后自动平滑收起（若用户未手动干预）
    LaunchedEffect(msg.isStreaming, msg.reasoning.isNotEmpty(), msg.content.isNotEmpty()) {
        if (userToggledReasoning) return@LaunchedEffect
        showReasoning = msg.isStreaming && msg.reasoning.isNotEmpty() && msg.content.isEmpty()
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(topStart = 6.dp, topEnd = 18.dp, bottomStart = 18.dp, bottomEnd = 18.dp),
        color = sem.cardSurface,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 15.dp, vertical = 13.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            // 实时查证状态行
            if (msg.isStreaming && msg.activity.isNotBlank()) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(14.dp),
                        strokeWidth = 1.8.dp,
                        color = sem.linkBlue,
                    )
                    Text(
                        text = msg.activity,
                        style = MaterialTheme.typography.labelMedium,
                        color = sem.inkSecondary,
                    )
                }
            }

            // 工具查证轨迹胶囊
            if (msg.events.isNotEmpty()) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    msg.events.take(4).forEach { ev ->
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Box(
                                modifier = Modifier
                                    .size(6.dp)
                                    .clip(CircleShape)
                                    .background(if (ev.status == "error") sem.offlineRed else sem.onlineGreen),
                            )
                            Text(
                                text = buildString {
                                    append(ev.label)
                                    if (ev.summary.isNotBlank()) {
                                        append(" · ")
                                        append(ev.summary)
                                    }
                                },
                                style = MaterialTheme.typography.labelSmall,
                                color = sem.inkTertiary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }
            }

            // 可折叠深度思考过程
            if (msg.reasoning.isNotBlank()) {
                Surface(
                    onClick = {
                        userToggledReasoning = true
                        showReasoning = !showReasoning
                    },
                    shape = RoundedCornerShape(10.dp),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 11.dp, vertical = 8.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Icon(
                                    imageVector = Icons.Outlined.Psychology,
                                    contentDescription = null,
                                    tint = sem.inkSecondary,
                                    modifier = Modifier.size(15.dp),
                                )
                                Text(
                                    text = if (msg.isStreaming && msg.content.isBlank()) "正在深度思考…" else "思考过程",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (msg.isStreaming && msg.content.isBlank()) sem.linkBlue else sem.inkSecondary,
                                )
                            }
                            Icon(
                                imageVector = if (showReasoning) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore,
                                contentDescription = null,
                                tint = sem.inkTertiary,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                        AnimatedVisibility(visible = showReasoning) {
                            Text(
                                text = msg.reasoning,
                                style = MaterialTheme.typography.bodySmall.copy(lineHeight = 18.sp),
                                color = sem.inkTertiary,
                                modifier = Modifier.padding(top = 8.dp),
                            )
                        }
                    }
                }
            }

            // 错误提示或 Markdown 正文（流式输出时附带动态闪烁光标与节奏指示）
            if (msg.error.isNotBlank()) {
                Text(
                    text = msg.error,
                    style = MaterialTheme.typography.bodyMedium,
                    color = sem.offlineRed,
                )
            } else if (msg.content.isNotBlank()) {
                SelectionContainer {
                    MarkdownText(
                        markdown = if (msg.isStreaming) "${msg.content}▍" else msg.content,
                        compact = true,
                        onCopyCode = onCopy,
                    )
                }
                if (msg.isStreaming) {
                    val pulse = rememberInfiniteTransition(label = "aiStreamPulse")
                    val alpha by pulse.animateFloat(
                        initialValue = 0.35f,
                        targetValue = 1f,
                        animationSpec = infiniteRepeatable(tween(650), RepeatMode.Reverse),
                        label = "aiPulseAlpha",
                    )
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(6.dp)
                                .graphicsLayer { this.alpha = alpha }
                                .clip(CircleShape)
                                .background(sem.linkBlue),
                        )
                        Text(
                            text = "正在生成回答…",
                            style = MaterialTheme.typography.labelSmall,
                            color = sem.inkTertiary,
                        )
                    }
                }
            }

            // 写操作确认执行卡片（新建笔记 / 建待办 / 存收件箱 / 记日报 / 触发自动化等）
            if (msg.proposals.isNotEmpty() || msg.execOutcome != null) {
                ProposalApprovalCard(
                    msgId = msg.id,
                    proposals = msg.proposals,
                    execOutcome = msg.execOutcome,
                    isExecuting = isExecuting,
                    isStreaming = msg.isStreaming,
                    onExecute = onExecuteProposals,
                )
            }

            // 参考引用来源折叠卡
            if (msg.citations.isNotEmpty()) {
                Surface(
                    onClick = { showCitations = !showCitations },
                    shape = RoundedCornerShape(10.dp),
                    color = MaterialTheme.colorScheme.background,
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 11.dp, vertical = 8.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = "参考本地来源 · ${msg.citations.size} 条",
                                style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                                color = sem.linkBlue,
                            )
                            Icon(
                                imageVector = if (showCitations) Icons.Outlined.ExpandLess else Icons.Outlined.ExpandMore,
                                contentDescription = null,
                                tint = sem.linkBlue,
                                modifier = Modifier.size(16.dp),
                            )
                        }
                        AnimatedVisibility(visible = showCitations) {
                            Column(
                                modifier = Modifier.padding(top = 8.dp),
                                verticalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                msg.citations.forEach { cite ->
                                    CitationRow(cite = cite)
                                }
                            }
                        }
                    }
                }
            }

            // 底部复制与模型标识
            if (!msg.isStreaming && msg.content.isNotBlank()) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(
                        text = msg.model,
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.inkTertiary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Row(
                        modifier = Modifier
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { onCopy(msg.content) }
                            .padding(horizontal = 8.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.ContentCopy,
                            contentDescription = "复制回答",
                            tint = sem.inkSecondary,
                            modifier = Modifier.size(14.dp),
                        )
                        Text(
                            text = "复制",
                            style = MaterialTheme.typography.labelSmall,
                            color = sem.inkSecondary,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ProposalApprovalCard(
    msgId: String,
    proposals: List<AiProposal>,
    execOutcome: com.daymark.companion.domain.model.AiExecOutcome?,
    isExecuting: Boolean,
    isStreaming: Boolean,
    onExecute: (List<AiProposal>) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var checkedIds by remember(msgId, proposals.size) {
        mutableStateOf(proposals.map { it.id }.toSet())
    }

    if (execOutcome != null) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            color = sem.onlineGreenSoft,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 13.dp, vertical = 11.dp),
                verticalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.CheckCircle,
                        contentDescription = null,
                        tint = sem.onlineGreen,
                        modifier = Modifier.size(16.dp),
                    )
                    Text(
                        text = "已执行 ${execOutcome.executed} / ${execOutcome.total} 项操作",
                        style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                        color = sem.onlineGreen,
                    )
                }
                execOutcome.results.forEach { res ->
                    Row(
                        verticalAlignment = Alignment.Top,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(
                            imageVector = if (res.ok) Icons.Rounded.Check else Icons.Outlined.ErrorOutline,
                            contentDescription = null,
                            tint = if (res.ok) sem.onlineGreen else sem.offlineRed,
                            modifier = Modifier
                                .padding(top = 2.dp)
                                .size(14.dp),
                        )
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = res.title,
                                style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                                color = sem.inkPrimary,
                            )
                            val sub = if (res.ok) res.detail else res.error
                            if (sub.isNotBlank()) {
                                Text(
                                    text = sub,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = if (res.ok) sem.inkSecondary else sem.offlineRed,
                                )
                            }
                        }
                    }
                }
            }
        }
        return
    }

    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.background,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(13.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.TaskAlt,
                        contentDescription = null,
                        tint = sem.linkBlue,
                        modifier = Modifier.size(16.dp),
                    )
                    Text(
                        text = "待确认操作 · ${proposals.size} 项",
                        style = MaterialTheme.typography.labelLarge.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkPrimary,
                    )
                }
                Text(
                    text = "确认后写入电脑",
                    style = MaterialTheme.typography.labelSmall,
                    color = sem.inkTertiary,
                )
            }

            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                proposals.forEachIndexed { idx, prop ->
                    if (idx > 0) HairlineDivider(startIndent = 0.dp, endIndent = 0.dp)
                    val checked = checkedIds.contains(prop.id)
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .clickable(enabled = !isExecuting) {
                                checkedIds = if (checked) checkedIds - prop.id else checkedIds + prop.id
                            }
                            .padding(vertical = 2.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Icon(
                            imageVector = if (checked) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank,
                            contentDescription = null,
                            tint = if (checked) sem.inkPrimary else sem.inkTertiary,
                            modifier = Modifier
                                .padding(top = 1.dp, end = 8.dp)
                                .size(19.dp),
                        )
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(3.dp),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Surface(
                                    shape = RoundedCornerShape(6.dp),
                                    color = sem.iconWell,
                                ) {
                                    Text(
                                        text = prop.label,
                                        style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Medium),
                                        color = sem.inkSecondary,
                                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.5.dp),
                                    )
                                }
                                Text(
                                    text = prop.title,
                                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium),
                                    color = sem.inkPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f),
                                )
                            }
                            if (prop.subtitle.isNotBlank()) {
                                Text(
                                    text = prop.subtitle,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = sem.inkTertiary,
                                )
                            }
                            if (prop.preview.isNotBlank()) {
                                Text(
                                    text = Formatters.stripMarkdownSnippet(prop.preview),
                                    style = MaterialTheme.typography.bodySmall,
                                    color = sem.inkSecondary,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                )
                            }
                        }
                    }
                }
            }

            val selectedList = proposals.filter { checkedIds.contains(it.id) }
            val ctaLabel = when {
                isExecuting -> "正在写入电脑…"
                selectedList.size == 1 && selectedList[0].kind == "create_note" -> "确认保存到笔记"
                selectedList.size == 1 && selectedList[0].kind == "create_todo" -> "确认创建待办"
                selectedList.size == 1 && selectedList[0].kind == "save_daily_entry" -> "确认记入日报"
                selectedList.size == 1 && selectedList[0].kind == "save_inbox" -> "确认存入收件箱"
                selectedList.size == 1 -> "确认${selectedList[0].label}"
                else -> "确认执行 ${selectedList.size} 项操作"
            }

            Button(
                onClick = { onExecute(selectedList) },
                enabled = selectedList.isNotEmpty() && !isExecuting && !isStreaming,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(42.dp),
                shape = RoundedCornerShape(11.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = sem.inkPrimary,
                    contentColor = MaterialTheme.colorScheme.background,
                ),
            ) {
                if (isExecuting) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        strokeWidth = 2.dp,
                        color = MaterialTheme.colorScheme.background,
                    )
                    Spacer(modifier = Modifier.width(8.dp))
                }
                Text(ctaLabel, style = MaterialTheme.typography.labelLarge)
            }
        }
    }
}

@Composable
private fun CitationRow(cite: AiCitation) {
    val sem = LocalDaymarkSemantics.current
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (cite.source.isNotBlank()) {
                Surface(
                    shape = RoundedCornerShape(6.dp),
                    color = sem.iconWell,
                ) {
                    Text(
                        text = cite.source,
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.inkSecondary,
                        modifier = Modifier.padding(horizontal = 6.dp, vertical = 1.dp),
                    )
                }
            }
            Text(
                text = cite.title.ifBlank { cite.ref },
                style = MaterialTheme.typography.labelMedium,
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (cite.day.isNotBlank()) {
                Text(
                    text = cite.day,
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
        if (cite.snippet.isNotBlank()) {
            Text(
                text = cite.snippet,
                style = MaterialTheme.typography.bodySmall,
                color = sem.inkSecondary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}
