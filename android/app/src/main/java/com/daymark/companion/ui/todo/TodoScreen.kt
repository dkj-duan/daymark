package com.daymark.companion.ui.todo

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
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
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.CheckCircle
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.RadioButtonUnchecked
import androidx.compose.material.icons.outlined.TaskAlt
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.TodoFilter
import com.daymark.companion.domain.model.TodoItem
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.FloatingInputBar
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.MinimalSegmentedBar
import com.daymark.companion.ui.components.MinimalTopHeader
import com.daymark.companion.ui.components.PaginationFooter
import com.daymark.companion.ui.components.SheetActionButton
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.TodoSkeletonList
import com.daymark.companion.ui.components.groupedRowShape
import com.daymark.companion.ui.records.VoiceCaptureSheet
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.launch

private const val TODO_PAGE_SIZE = 20

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TodoScreen(
    repository: CompanionRepository,
    onNotify: (String) -> Unit,
) {
    val scope = rememberCoroutineScope()
    val haptic = LocalHapticFeedback.current
    val sem = LocalDaymarkSemantics.current
    val offlineCount by repository.offlineCount.collectAsState(initial = 0)
    val todoRevision by repository.todoRevision.collectAsState()

    val listState = rememberLazyListState()
    var filter by remember { mutableStateOf(TodoFilter.TODAY) }
    val initCached = remember { repository.getCachedTodos(TodoFilter.TODAY) }
    var items by remember { mutableStateOf(initCached?.first?.items.orEmpty()) }
    var fromLive by remember { mutableStateOf(initCached?.second ?: true) }
    var loading by remember { mutableStateOf(false) }
    var loadedOnce by remember { mutableStateOf(initCached != null) }
    var loadingMore by remember { mutableStateOf(false) }
    var hasMore by remember { mutableStateOf(initCached?.first?.hasMore ?: false) }
    var totalCount by remember { mutableStateOf(initCached?.first?.total) }
    var loadMoreError by remember { mutableStateOf<String?>(null) }
    var requestGen by remember { mutableIntStateOf(0) }

    var quickDraft by remember { mutableStateOf("") }
    var showAddSheet by remember { mutableStateOf(false) }
    var selectedTodo by remember { mutableStateOf<TodoItem?>(null) }
    var showVoiceCapture by remember { mutableStateOf(false) }

    fun load(manual: Boolean = false, silent: Boolean = false) {
        val gen = ++requestGen
        val targetFilter = filter
        scope.launch {
            if (!silent) loading = true
            loadingMore = false
            loadMoreError = null
            val (page, live) = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val fetched = repository.fetchTodos(targetFilter, limit = TODO_PAGE_SIZE, offset = 0)
                minShimmer?.await()
                fetched
            }
            if (gen != requestGen) return@launch
            items = page.items
            hasMore = page.hasMore
            totalCount = page.total
            fromLive = live
            if (!silent) loading = false
            loadedOnce = true
            repository.saveCachedTodos(targetFilter, page, live)
            if (manual) {
                onNotify(if (live) "待办已刷新" else "电脑离线，当前显示本地缓存")
            }
        }
    }

    fun loadMore() {
        if (loading || loadingMore || !hasMore) return
        val gen = requestGen
        val targetFilter = filter
        val offset = items.size
        scope.launch {
            loadingMore = true
            loadMoreError = null
            val (page, live) = repository.fetchTodos(targetFilter, limit = TODO_PAGE_SIZE, offset = offset)
            if (gen != requestGen) return@launch
            if (!live && page.items.isEmpty()) {
                loadMoreError = "加载失败"
            } else {
                val merged = (items + page.items).distinctBy { it.id }
                items = merged
                hasMore = page.hasMore
                val finalTotal = page.total ?: totalCount
                totalCount = finalTotal
                repository.saveCachedTodos(targetFilter, page.copy(items = merged, total = finalTotal), live)
            }
            loadingMore = false
        }
    }

    fun toggle(todo: TodoItem) {
        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
        scope.launch {
            when (val res = repository.toggleTodo(todo.id)) {
                is AppResult.Success -> {
                    repository.invalidateTodoCaches()
                    onNotify(if (todo.done) "已恢复为待办" else "已完成「${todo.title.take(18)}」")
                    load(manual = false)
                }
                is AppResult.Failure -> onNotify(res.message)
            }
        }
    }

    fun submitQuick() {
        val trimmed = quickDraft.trim()
        if (trimmed.isEmpty()) {
            showAddSheet = true
            return
        }
        scope.launch {
            when (val res = repository.createTodo(title = trimmed)) {
                is AppResult.Success -> {
                    quickDraft = ""
                    repository.invalidateTodoCaches()
                    onNotify(res.data)
                    load(manual = false)
                }
                is AppResult.Failure -> onNotify(res.message)
            }
        }
    }

    LaunchedEffect(filter, todoRevision) {
        val cached = repository.getCachedTodos(filter)
        if (cached != null) {
            items = cached.first.items
            hasMore = cached.first.hasMore
            totalCount = cached.first.total
            fromLive = cached.second
            loading = false
            loadingMore = false
            loadMoreError = null
            loadedOnce = true
            // 0ms 先出缓存，静默 SWR 同步最新待办（零骨架闪屏）
            load(manual = false, silent = true)
        } else {
            listState.scrollToItem(0)
            items = emptyList()
            hasMore = false
            totalCount = null
            loadedOnce = false
            load(manual = false, silent = false)
        }
    }

    LaunchedEffect(listState, hasMore, loadingMore, loading, items.size) {
        snapshotFlow {
            val info = listState.layoutInfo
            val lastVisible = info.visibleItemsInfo.lastOrNull()?.index ?: -1
            lastVisible >= (info.totalItemsCount - 3).coerceAtLeast(0) && info.totalItemsCount > 0
        }
            .distinctUntilChanged()
            .filter { it }
            .collect { loadMore() }
    }

    val subtitle = buildString {
        append(Formatters.todayHeading())
        val shownTotal = totalCount ?: items.size.takeIf { it > 0 }
        if (shownTotal != null && shownTotal > 0) append(" · $shownTotal 项")
        if (offlineCount > 0) append(" · 待同步 $offlineCount")
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .statusBarsPadding()
            .imePadding(),
    ) {
        MinimalTopHeader(
            title = "待办",
            subtitle = subtitle,
        )

        MinimalSegmentedBar(
            options = listOf("今日", "逾期", "即将", "已完成"),
            selectedIndex = TodoFilter.entries.indexOf(filter).coerceAtLeast(0),
            onSelect = { filter = TodoFilter.entries[it] },
        )

        Spacer(modifier = Modifier.height(6.dp))

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { load(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = loading,
                skeleton = { TodoSkeletonList(rowCount = 7) },
                content = {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(top = 6.dp, bottom = 20.dp),
            ) {
            if (!fromLive && loadedOnce) {
                item(key = "offline-banner") {
                    Text(
                        text = "当前展示离线缓存 · 新建待办将在连回电脑后自动同步",
                        style = MaterialTheme.typography.bodySmall,
                        color = sem.warnAmber,
                        modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                    )
                }
            }

            if (items.isEmpty()) {
                item(key = "todo-empty") {
                    EmptyStateView(
                        icon = Icons.Outlined.TaskAlt,
                        title = "「${filter.label}」暂无待办",
                        subtitle = "在下方直接输入，支持 #标签 和 !高 快捷语法",
                    )
                }
            } else {
                item(key = "todo-hdr") {
                    MinimalSectionTitle(
                        title = filter.label,
                        count = totalCount ?: items.size,
                    )
                }
                itemsIndexed(
                    items = items,
                    key = { _, todo -> todo.id },
                ) { idx, todo ->
                    Surface(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 16.dp),
                        shape = groupedRowShape(idx, items.size, 16.dp),
                        color = sem.cardSurface,
                        shadowElevation = 0.dp,
                    ) {
                        Column {
                            if (idx > 0) HairlineDivider(startIndent = 58.dp, endIndent = 16.dp)
                            SwipeableTodoRow(
                                todo = todo,
                                isOverdueView = filter == TodoFilter.OVERDUE,
                                onToggle = { toggle(todo) },
                                onClick = { selectedTodo = todo },
                            )
                        }
                    }
                }
                item(key = "todo-footer") {
                    PaginationFooter(
                        hasMore = hasMore,
                        loadingMore = loadingMore,
                        error = loadMoreError,
                        itemCount = items.size,
                        totalCount = totalCount,
                        minDoneHintCount = 6,
                        onLoadMore = { loadMore() },
                    )
                }
            }
        }
                },
            )
        }

        val hasDraft = quickDraft.isNotBlank()
        FloatingInputBar(
            value = quickDraft,
            onValueChange = { quickDraft = it },
            placeholder = "快速记一条待办（支持 #标签 !高）",
            actionIcon = if (hasDraft) Icons.AutoMirrored.Rounded.Send else Icons.Rounded.Add,
            actionContentDescription = if (hasDraft) "添加待办" else "新建待办",
            actionTint = if (hasDraft) sem.linkBlue else sem.inkPrimary,
            leadingContent = {
                Box(
                    modifier = Modifier
                        .size(30.dp)
                        .clip(CircleShape)
                        .clickable {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            showVoiceCapture = true
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = Icons.Outlined.Mic,
                        contentDescription = "语音记待办",
                        tint = sem.inkSecondary,
                        modifier = Modifier.size(19.dp),
                    )
                }
            },
            onActionClick = { submitQuick() },
            onSubmit = { submitQuick() },
        )
    }

    if (showVoiceCapture) {
        VoiceCaptureSheet(
            repository = repository,
            initialTarget = "todo",
            onDismiss = { showVoiceCapture = false },
            onCommitted = { _, msg ->
                showVoiceCapture = false
                onNotify(msg)
                load(manual = false, silent = true)
            },
            onNotify = onNotify,
        )
    }

    selectedTodo?.let { todo ->
        TodoDetailSheet(
            todo = todo,
            onDismiss = { selectedTodo = null },
            onToggle = {
                selectedTodo = null
                toggle(todo)
            },
        )
    }

    if (showAddSheet) {
        AddTodoSheet(
            onDismiss = { showAddSheet = false },
            onSubmit = { title, notes, priority ->
                showAddSheet = false
                scope.launch {
                    when (val res = repository.createTodo(title = title, notes = notes, priority = priority)) {
                        is AppResult.Success -> {
                            repository.invalidateTodoCaches()
                            onNotify(res.data)
                            load(manual = false)
                        }
                        is AppResult.Failure -> onNotify(res.message)
                    }
                }
            },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun SwipeableTodoRow(
    todo: TodoItem,
    isOverdueView: Boolean,
    onToggle: () -> Unit,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val ringTint = when {
        todo.done -> sem.onlineGreen
        todo.priority == 2 -> sem.offlineRed
        todo.priority == 1 -> sem.inkSecondary
        else -> sem.inkTertiary
    }

    val dismissState = rememberSwipeToDismissBoxState(
        confirmValueChange = { value ->
            if (value == SwipeToDismissBoxValue.StartToEnd) {
                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                onToggle()
            }
            false
        },
        positionalThreshold = { it * 0.34f },
    )

    SwipeToDismissBox(
        state = dismissState,
        enableDismissFromEndToStart = false,
        backgroundContent = {
            val active = dismissState.dismissDirection == SwipeToDismissBoxValue.StartToEnd
            val bg by animateColorAsState(
                targetValue = if (active) sem.onlineGreenSoft else Color.Transparent,
                animationSpec = tween(DaymarkMotion.PRESS_MS),
                label = "todoSwipeBg",
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(bg)
                    .padding(horizontal = 22.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (active) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Icon(Icons.Rounded.Check, contentDescription = null, tint = sem.onlineGreen, modifier = Modifier.size(19.dp))
                        Text(
                            text = if (todo.done) "恢复待办" else "完成",
                            style = MaterialTheme.typography.labelLarge,
                            color = sem.onlineGreen,
                        )
                    }
                }
            }
        },
        content = {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(sem.cardSurface)
                    .clickable(onClick = onClick)
                    .padding(start = 6.dp, end = 16.dp, top = 8.dp, bottom = 8.dp),
                verticalAlignment = Alignment.Top,
            ) {
                Box(
                    modifier = Modifier
                        .size(48.dp)
                        .clip(CircleShape)
                        .clickable(onClick = onToggle),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = if (todo.done) Icons.Outlined.CheckCircle else Icons.Outlined.RadioButtonUnchecked,
                        contentDescription = if (todo.done) "恢复未完成" else "标记完成",
                        tint = ringTint,
                        modifier = Modifier.size(22.dp),
                    )
                }

                Column(
                    modifier = Modifier
                        .weight(1f)
                        .padding(top = 12.dp, bottom = 4.dp),
                    verticalArrangement = Arrangement.spacedBy(4.dp),
                ) {
                    Text(
                        text = todo.title,
                        style = MaterialTheme.typography.bodyLarge.copy(
                            fontWeight = FontWeight.Medium,
                            textDecoration = if (todo.done) TextDecoration.LineThrough else TextDecoration.None,
                        ),
                        color = if (todo.done) sem.inkTertiary else sem.inkPrimary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (todo.notes.isNotBlank()) {
                        Text(
                            text = todo.notes,
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    if (todo.dueAt != null || todo.tags.isNotEmpty() || todo.priority == 2) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(4.dp),
                            modifier = Modifier.padding(top = 2.dp),
                        ) {
                            if (todo.priority == 2 && !todo.done) {
                                CompactTag("高优先", sem.offlineRed, sem.offlineRedSoft)
                            }
                            todo.dueAt?.let { due ->
                                val overdue = !todo.done && (isOverdueView || due < System.currentTimeMillis())
                                CompactTag(
                                    text = Formatters.relativeTime(due),
                                    fg = if (overdue) sem.offlineRed else sem.inkSecondary,
                                    bg = if (overdue) sem.offlineRedSoft else sem.iconWell,
                                )
                            }
                            todo.tags.take(3).forEach { tag ->
                                CompactTag("#$tag", sem.inkSecondary, sem.iconWell)
                            }
                        }
                    }
                }
            }
        },
    )
}

@Composable
private fun CompactTag(text: String, fg: Color, bg: Color) {
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(bg)
            .padding(horizontal = 7.dp, vertical = 2.dp),
    ) {
        Text(
            text = text,
            style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
            color = fg,
            maxLines = 1,
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
private fun TodoDetailSheet(
    todo: TodoItem,
    onDismiss: () -> Unit,
    onToggle: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = sem.cardSurface,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .padding(horizontal = 20.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Text(
                text = todo.title,
                style = MaterialTheme.typography.titleLarge,
                color = sem.inkPrimary,
            )
            if (todo.notes.isNotBlank()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(12.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .padding(14.dp),
                ) {
                    Text(
                        text = todo.notes,
                        style = MaterialTheme.typography.bodyMedium,
                        color = sem.inkSecondary,
                    )
                }
            }
            FlowRow(
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                val priLabel = when (todo.priority) {
                    2 -> "高优先级"
                    0 -> "低优先级"
                    else -> "中优先级"
                }
                CompactTag(
                    priLabel,
                    if (todo.priority == 2) sem.offlineRed else sem.inkSecondary,
                    if (todo.priority == 2) sem.offlineRedSoft else sem.iconWell,
                )
                todo.dueAt?.let { due ->
                    CompactTag(Formatters.exactDateTime(due), sem.inkSecondary, sem.iconWell)
                }
                todo.tags.forEach { tag ->
                    CompactTag("#$tag", sem.linkBlue, sem.linkBlueSoft)
                }
            }
            SheetActionButton(
                icon = if (todo.done) Icons.Outlined.RadioButtonUnchecked else Icons.Rounded.Check,
                label = if (todo.done) "恢复为未完成" else "标记为已完成",
                tint = MaterialTheme.colorScheme.background,
                containerColor = if (todo.done) sem.inkSecondary else sem.inkPrimary,
                onClick = onToggle,
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(modifier = Modifier.height(8.dp))
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun AddTodoSheet(
    onDismiss: () -> Unit,
    onSubmit: (title: String, notes: String, priority: Int) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var title by remember { mutableStateOf("") }
    var notes by remember { mutableStateOf("") }
    var priority by remember { mutableIntStateOf(1) }

    val fieldColors = OutlinedTextFieldDefaults.colors(
        unfocusedContainerColor = MaterialTheme.colorScheme.background,
        focusedContainerColor = MaterialTheme.colorScheme.background,
        unfocusedBorderColor = Color.Transparent,
        focusedBorderColor = sem.inkPrimary,
    )

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = sem.cardSurface,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .imePadding()
                .padding(horizontal = 20.dp, vertical = 8.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Text("新建待办", style = MaterialTheme.typography.titleLarge, color = sem.inkPrimary)
            OutlinedTextField(
                value = title,
                onValueChange = { title = it },
                placeholder = { Text("要做什么？例如：提交周报 #工作 !高") },
                singleLine = true,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            OutlinedTextField(
                value = notes,
                onValueChange = { notes = it },
                placeholder = { Text("备注（可选）") },
                minLines = 2,
                maxLines = 4,
                shape = RoundedCornerShape(14.dp),
                colors = fieldColors,
                modifier = Modifier.fillMaxWidth(),
            )
            MinimalSegmentedBar(
                options = listOf("低优先", "中优先", "高优先"),
                selectedIndex = priority,
                onSelect = { priority = it },
                modifier = Modifier.padding(horizontal = 0.dp),
            )
            Spacer(modifier = Modifier.height(2.dp))
            Button(
                onClick = { if (title.isNotBlank()) onSubmit(title.trim(), notes.trim(), priority) },
                enabled = title.isNotBlank(),
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                shape = RoundedCornerShape(13.dp),
                colors = ButtonDefaults.buttonColors(
                    containerColor = sem.inkPrimary,
                    contentColor = MaterialTheme.colorScheme.background,
                ),
            ) {
                Text("添加到电脑待办", style = MaterialTheme.typography.labelLarge)
            }
            Spacer(modifier = Modifier.height(8.dp))
        }
    }
}
