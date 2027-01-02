package com.daymark.companion.ui.records

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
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
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.outlined.Archive
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.AutoStories
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Mic
import androidx.compose.material.icons.outlined.MoreHoriz
import androidx.compose.material.icons.outlined.PushPin
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.DailyEntry
import com.daymark.companion.domain.model.DevlogEntry
import com.daymark.companion.domain.model.InboxItem
import com.daymark.companion.domain.model.NoteFolder
import com.daymark.companion.domain.model.NoteSummary
import com.daymark.companion.domain.model.PageResult
import com.daymark.companion.ui.components.DailyFullPageSkeleton
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DevlogArticleSkeleton
import com.daymark.companion.ui.components.DevlogSkeletonList
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.FloatingInputBar
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.GroupedListCard
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.IconSquircle
import com.daymark.companion.ui.components.InboxSkeletonList
import com.daymark.companion.ui.components.MarkdownText
import com.daymark.companion.ui.components.MinimalSectionTitle
import com.daymark.companion.ui.components.MinimalSegmentedBar
import com.daymark.companion.ui.components.MinimalTopHeader
import com.daymark.companion.ui.components.NotesFullPageSkeleton
import com.daymark.companion.ui.components.PaginationFooter
import com.daymark.companion.ui.components.SheetActionButton
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.groupedRowShape
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.filter
import kotlinx.coroutines.launch

private val DAILY_PREFIXES = listOf("完成：", "推进：", "修复：", "沟通：", "待跟进：")
private const val INBOX_PAGE_SIZE = 20
private const val NOTES_PAGE_SIZE = 15
private const val DEVLOG_PAGE_SIZE = 15
private const val FOLDER_FAVORITES = "__favorites__"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RecordsScreen(
    repository: CompanionRepository,
    onOpenAi: () -> Unit = {},
    onOpenNote: (NoteSummary) -> Unit = {},
    onNotify: (String) -> Unit,
    initialSubTab: Int = 0,
    subTabNonce: Int = 0,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current

    val listState = rememberLazyListState()
    val recordsRevision by repository.recordsRevision.collectAsState()
    var subTab by rememberSaveable { mutableIntStateOf(initialSubTab.coerceIn(0, 3)) } // 0=收件箱 1=日报 2=笔记 3=日志

    LaunchedEffect(subTabNonce) {
        if (subTabNonce > 0) {
            subTab = initialSubTab.coerceIn(0, 3)
        }
    }

    val initInbox = remember { repository.getCachedInbox() }
    var inboxItems by remember { mutableStateOf(initInbox?.first?.items.orEmpty()) }
    var inboxLive by remember { mutableStateOf(initInbox?.second ?: true) }
    var inboxLoading by remember { mutableStateOf(false) }
    var inboxLoadedOnce by remember { mutableStateOf(initInbox != null) }
    var inboxLoadingMore by remember { mutableStateOf(false) }
    var inboxHasMore by remember { mutableStateOf(initInbox?.first?.hasMore ?: false) }
    var inboxTotal by remember { mutableStateOf(initInbox?.first?.total) }
    var inboxMoreError by remember { mutableStateOf<String?>(null) }
    var inboxGen by remember { mutableIntStateOf(0) }

    val initDaily = remember { repository.getCachedDaily() }
    var dailyEntries by remember { mutableStateOf(initDaily.orEmpty()) }
    var dailyLoading by remember { mutableStateOf(false) }
    var dailyGen by remember { mutableIntStateOf(0) }

    val initNotes = remember { repository.getCachedNotes() }
    val favoriteNotes by repository.observeFavoriteNotes().collectAsState(initial = emptyList())
    var notes by remember { mutableStateOf(initNotes?.first?.items.orEmpty()) }
    var noteFolders by remember { mutableStateOf(initNotes?.first?.folders.orEmpty()) }
    var noteTotal by remember { mutableIntStateOf(initNotes?.first?.total ?: 0) }
    var notesLoading by remember { mutableStateOf(false) }
    var notesLoadedOnce by remember { mutableStateOf(initNotes != null) }
    var notesLoadingMore by remember { mutableStateOf(false) }
    var notesHasMore by remember { mutableStateOf(initNotes?.first?.hasMore ?: false) }
    var notesPage by remember { mutableIntStateOf(initNotes?.second ?: 1) }
    var notesMoreError by remember { mutableStateOf<String?>(null) }
    var notesQuery by remember { mutableStateOf("") }
    var selectedFolder by remember { mutableStateOf("") } // ""=全部, FOLDER_FAVORITES=离线收藏, 其他=分组名
    var notesGen by remember { mutableIntStateOf(0) }

    val initDevlog = remember { repository.getCachedDevlogs() }
    var devlogs by remember { mutableStateOf(initDevlog?.first?.items.orEmpty()) }
    var devlogLoading by remember { mutableStateOf(false) }
    var devlogLoadedOnce by remember { mutableStateOf(initDevlog != null) }
    var devlogLoadingMore by remember { mutableStateOf(false) }
    var devlogHasMore by remember { mutableStateOf(initDevlog?.first?.hasMore ?: false) }
    var devlogPage by remember { mutableIntStateOf(initDevlog?.second ?: 1) }
    var devlogMoreError by remember { mutableStateOf<String?>(null) }
    var devlogQuery by remember { mutableStateOf("") }
    var devlogGen by remember { mutableIntStateOf(0) }

    var selectedInbox by remember { mutableStateOf<InboxItem?>(null) }
    var selectedDevlog by remember { mutableStateOf<DevlogEntry?>(null) }
    var showVoiceCapture by remember { mutableStateOf(false) }

    var inboxDraft by remember { mutableStateOf("") }
    var dailyTitle by remember { mutableStateOf("") }
    var dailyContent by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }

    fun loadNotes(manual: Boolean = false, query: String = notesQuery, folder: String = selectedFolder, silent: Boolean = false) {
        if (folder == FOLDER_FAVORITES) {
            if (manual) onNotify("离线收藏已就绪（共 ${favoriteNotes.size} 篇）")
            return
        }
        val gen = ++notesGen
        scope.launch {
            if (!silent) notesLoading = true
            notesLoadingMore = false
            notesMoreError = null
            val r = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val fetched = repository.fetchNotes(
                    query = query.trim(),
                    folder = folder,
                    page = 1,
                    pageSize = NOTES_PAGE_SIZE,
                )
                minShimmer?.await()
                fetched
            }
            if (gen != notesGen) return@launch
            when (r) {
                is AppResult.Success -> {
                    notes = r.data.items
                    noteFolders = r.data.folders
                    noteTotal = r.data.total
                    notesHasMore = r.data.hasMore
                    notesPage = 1
                    if (query.isBlank() && folder.isBlank()) {
                        repository.saveCachedNotes(r.data, 1)
                    }
                    if (manual) onNotify("笔记已刷新")
                }
                is AppResult.Failure -> {
                    if (manual || (!silent && !notesLoadedOnce)) onNotify(r.message)
                }
            }
            if (!silent) notesLoading = false
            notesLoadedOnce = true
        }
    }

    fun loadMoreNotes() {
        if (selectedFolder == FOLDER_FAVORITES || notesLoading || notesLoadingMore || !notesHasMore) return
        val gen = notesGen
        val nextPage = notesPage + 1
        scope.launch {
            notesLoadingMore = true
            notesMoreError = null
            when (
                val r = repository.fetchNotes(
                    query = notesQuery.trim(),
                    folder = selectedFolder,
                    page = nextPage,
                    pageSize = NOTES_PAGE_SIZE,
                )
            ) {
                is AppResult.Success -> {
                    if (gen != notesGen) return@launch
                    val merged = (notes + r.data.items).distinctBy { it.uid }
                    notes = merged
                    notesHasMore = r.data.hasMore
                    notesPage = nextPage
                    noteTotal = r.data.total
                    if (notesQuery.isBlank() && selectedFolder.isBlank()) {
                        repository.saveCachedNotes(r.data.copy(items = merged), nextPage)
                    }
                }
                is AppResult.Failure -> {
                    if (gen != notesGen) return@launch
                    notesMoreError = "加载失败"
                }
            }
            notesLoadingMore = false
        }
    }

    fun loadDevlogs(manual: Boolean = false, query: String = devlogQuery, silent: Boolean = false) {
        val gen = ++devlogGen
        scope.launch {
            if (!silent) devlogLoading = true
            devlogLoadingMore = false
            devlogMoreError = null
            val r = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val fetched = repository.fetchDevlogs(query = query.trim(), page = 1, pageSize = DEVLOG_PAGE_SIZE)
                minShimmer?.await()
                fetched
            }
            if (gen != devlogGen) return@launch
            when (r) {
                is AppResult.Success -> {
                    devlogs = r.data.items
                    devlogHasMore = r.data.hasMore
                    devlogPage = 1
                    if (query.isBlank()) {
                        repository.saveCachedDevlogs(r.data, 1)
                    }
                    if (manual) onNotify("开发日志已刷新")
                }
                is AppResult.Failure -> {
                    if (!silent || manual) onNotify(r.message)
                }
            }
            if (!silent) devlogLoading = false
            devlogLoadedOnce = true
        }
    }

    fun loadCurrent(manual: Boolean = false, silent: Boolean = false) {
        when (subTab) {
            0 -> {
                val gen = ++inboxGen
                scope.launch {
                    if (!silent) inboxLoading = true
                    inboxLoadingMore = false
                    inboxMoreError = null
                    val (page, live) = coroutineScope {
                        val minShimmer = if (manual) async { delay(680L) } else null
                        val fetched = repository.fetchInbox(limit = INBOX_PAGE_SIZE, offset = 0)
                        minShimmer?.await()
                        fetched
                    }
                    if (gen != inboxGen) return@launch
                    inboxItems = page.items
                    inboxHasMore = page.hasMore
                    inboxTotal = page.total
                    inboxLive = live
                    if (!silent) inboxLoading = false
                    inboxLoadedOnce = true
                    repository.saveCachedInbox(page, live)
                    if (manual) {
                        onNotify(if (live) "收件箱已刷新" else "电脑离线，当前显示本地缓存")
                    }
                }
            }
            1 -> {
                val gen = ++dailyGen
                scope.launch {
                    if (!silent) dailyLoading = true
                    val r = coroutineScope {
                        val minShimmer = if (manual) async { delay(680L) } else null
                        val fetched = repository.fetchDailyEntries()
                        minShimmer?.await()
                        fetched
                    }
                    if (gen != dailyGen) return@launch
                    when (r) {
                        is AppResult.Success -> {
                            dailyEntries = r.data
                            if (manual) onNotify("今日日报已刷新")
                        }
                        is AppResult.Failure -> {
                            if (manual) onNotify(r.message)
                        }
                    }
                    if (!silent) dailyLoading = false
                }
            }
            2 -> loadNotes(manual = manual, silent = silent)
            else -> loadDevlogs(manual = manual, silent = silent)
        }
    }

    fun loadMoreInbox() {
        if (inboxLoading || inboxLoadingMore || !inboxHasMore) return
        val gen = inboxGen
        val offset = inboxItems.size
        scope.launch {
            inboxLoadingMore = true
            inboxMoreError = null
            val (page, live) = repository.fetchInbox(limit = INBOX_PAGE_SIZE, offset = offset)
            if (gen != inboxGen) return@launch
            if (!live && page.items.isEmpty()) {
                inboxMoreError = "加载失败"
            } else {
                val merged = (inboxItems + page.items).distinctBy { it.id }
                inboxItems = merged
                inboxHasMore = page.hasMore
                val finalTotal = page.total ?: inboxTotal
                inboxTotal = finalTotal
                repository.saveCachedInbox(page.copy(items = merged, total = finalTotal), live)
            }
            inboxLoadingMore = false
        }
    }

    fun loadMoreDevlogs() {
        if (devlogLoading || devlogLoadingMore || !devlogHasMore) return
        val gen = devlogGen
        val nextPage = devlogPage + 1
        scope.launch {
            devlogLoadingMore = true
            devlogMoreError = null
            when (val r = repository.fetchDevlogs(query = devlogQuery.trim(), page = nextPage, pageSize = DEVLOG_PAGE_SIZE)) {
                is AppResult.Success -> {
                    if (gen != devlogGen) return@launch
                    val merged = (devlogs + r.data.items).distinctBy { it.day }
                    devlogs = merged
                    devlogHasMore = r.data.hasMore
                    devlogPage = nextPage
                    if (devlogQuery.isBlank()) {
                        repository.saveCachedDevlogs(r.data.copy(items = merged), nextPage)
                    }
                }
                is AppResult.Failure -> {
                    if (gen != devlogGen) return@launch
                    devlogMoreError = "加载失败"
                }
            }
            devlogLoadingMore = false
        }
    }

    fun performInboxAction(item: InboxItem, action: String) {
        scope.launch {
            when (val r = repository.inboxAction(item.id, action)) {
                is AppResult.Success -> {
                    val remaining = inboxItems.filterNot { it.id == item.id }
                    inboxItems = remaining
                    val updatedTotal = inboxTotal?.let { (it - 1).coerceAtLeast(0) }
                    inboxTotal = updatedTotal
                    repository.saveCachedInbox(
                        PageResult(items = remaining, hasMore = inboxHasMore, total = updatedTotal),
                        inboxLive,
                    )
                    if (action == "todo") repository.invalidateTodoCaches()
                    val msg = when (action) {
                        "todo" -> "已转为今日待办"
                        "archive" -> "已归档"
                        "delete" -> "已删除"
                        else -> "已完成"
                    }
                    onNotify(msg)
                }
                is AppResult.Failure -> onNotify(r.message)
            }
        }
    }

    fun submitInboxDraft() {
        val txt = inboxDraft.trim()
        if (txt.isEmpty() || busy) return
        scope.launch {
            busy = true
            when (val r = repository.createInbox(txt.take(60), txt)) {
                is AppResult.Success -> {
                    inboxDraft = ""
                    onNotify(r.data)
                    loadCurrent()
                }
                is AppResult.Failure -> onNotify(r.message)
            }
            busy = false
        }
    }

    fun copyText(text: String) {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("daymark", text))
        onNotify("已复制到剪贴板")
    }

    LaunchedEffect(subTab) {
        listState.scrollToItem(0)
    }

    LaunchedEffect(subTab, recordsRevision) {
        when (subTab) {
            0 -> {
                val cached = repository.getCachedInbox()
                if (cached != null) {
                    inboxItems = cached.first.items
                    inboxHasMore = cached.first.hasMore
                    inboxTotal = cached.first.total
                    inboxLive = cached.second
                    inboxLoadedOnce = true
                    loadCurrent(manual = false, silent = true)
                } else {
                    loadCurrent(manual = false, silent = false)
                }
            }
            1 -> {
                val cached = repository.getCachedDaily()
                if (cached != null) {
                    dailyEntries = cached
                    loadCurrent(manual = false, silent = true)
                } else {
                    loadCurrent(manual = false, silent = false)
                }
            }
            2 -> {
                val cached = repository.getCachedNotes()
                if (cached != null && notesQuery.isBlank() && selectedFolder.isBlank()) {
                    notes = cached.first.items
                    noteFolders = cached.first.folders
                    noteTotal = cached.first.total
                    notesHasMore = cached.first.hasMore
                    notesPage = cached.second
                    notesLoadedOnce = true
                    loadNotes(manual = false, silent = true)
                } else {
                    loadNotes(manual = false, silent = false)
                }
            }
            3 -> {
                val cached = repository.getCachedDevlogs()
                if (cached != null && devlogQuery.isBlank()) {
                    devlogs = cached.first.items
                    devlogHasMore = cached.first.hasMore
                    devlogPage = cached.second
                    devlogLoadedOnce = true
                    loadDevlogs(manual = false, silent = true)
                } else {
                    loadDevlogs(manual = false, silent = false)
                }
            }
        }
    }

    LaunchedEffect(
        listState,
        subTab,
        inboxHasMore,
        inboxLoadingMore,
        inboxLoading,
        notesHasMore,
        notesLoadingMore,
        notesLoading,
        devlogHasMore,
        devlogLoadingMore,
        devlogLoading,
    ) {
        snapshotFlow {
            val info = listState.layoutInfo
            val lastVisible = info.visibleItemsInfo.lastOrNull()?.index ?: -1
            lastVisible >= (info.totalItemsCount - 3).coerceAtLeast(0) && info.totalItemsCount > 0
        }
            .distinctUntilChanged()
            .filter { it }
            .collect {
                when (subTab) {
                    0 -> loadMoreInbox()
                    2 -> loadMoreNotes()
                    3 -> loadMoreDevlogs()
                }
            }
    }

    val subtitle = when (subTab) {
        0 -> {
            val total = inboxTotal ?: inboxItems.size
            if (total > 0) "$total 条待整理 · 左滑归档 · 右滑转待办" else "跨端灵感与摘录暂存"
        }
        1 -> Formatters.todayHeading()
        2 -> when {
            selectedFolder == FOLDER_FAVORITES -> "已离线收藏 ${favoriteNotes.size} 篇，断网可读"
            notesHasMore && noteTotal > 0 -> "已加载 ${notes.size} / $noteTotal 篇 · 下滑加载更多"
            noteTotal > 0 -> "共 $noteTotal 篇笔记 · 支持全文检索与离线收藏"
            else -> "浏览电脑端 Markdown 笔记"
        }
        else -> if (devlogs.isNotEmpty()) {
            if (devlogHasMore) "已加载 ${devlogs.size} 篇 · 下滑加载更多" else "已归档 ${devlogs.size} 篇日志"
        } else {
            "按日回看开发轨迹"
        }
    }

    val isScrolledDown by remember {
        derivedStateOf {
            listState.firstVisibleItemIndex > 0 || listState.firstVisibleItemScrollOffset > 8
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .statusBarsPadding()
            .imePadding(),
    ) {
        MinimalTopHeader(
            title = "记录",
            subtitle = subtitle,
            trailing = {
                IconButton(
                    onClick = onOpenAi,
                    modifier = Modifier.size(44.dp),
                ) {
                    Icon(
                        imageVector = Icons.Outlined.AutoAwesome,
                        contentDescription = "AI 知识库问答",
                        tint = sem.inkPrimary,
                        modifier = Modifier.size(21.dp),
                    )
                }
            },
        )

        MinimalSegmentedBar(
            options = listOf("收件箱", "日报", "笔记", "日志"),
            selectedIndex = subTab,
            onSelect = { subTab = it },
        )

        // 固定吸顶搜索栏与分组筛选条（列表滚动时固定不动）
        if (subTab == 2) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 10.dp, bottom = 8.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                InlineSearchField(
                    value = notesQuery,
                    placeholder = "搜索笔记标题或正文…",
                    onValueChange = { notesQuery = it },
                    onSubmit = {
                        scope.launch { listState.scrollToItem(0) }
                        loadNotes(manual = false, query = notesQuery, folder = selectedFolder)
                    },
                    onClear = {
                        notesQuery = ""
                        scope.launch { listState.scrollToItem(0) }
                        loadNotes(manual = false, query = "", folder = selectedFolder)
                    },
                )
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 16.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    FolderFilterPill(
                        label = "全部",
                        selected = selectedFolder.isEmpty(),
                        onClick = {
                            if (selectedFolder.isNotEmpty()) {
                                selectedFolder = ""
                                scope.launch { listState.scrollToItem(0) }
                                loadNotes(manual = false, query = notesQuery, folder = "")
                            }
                        },
                    )
                    FolderFilterPill(
                        label = if (favoriteNotes.isNotEmpty()) "已收藏 ${favoriteNotes.size}" else "已收藏",
                        selected = selectedFolder == FOLDER_FAVORITES,
                        onClick = {
                            selectedFolder = FOLDER_FAVORITES
                            scope.launch { listState.scrollToItem(0) }
                        },
                    )
                    noteFolders.forEach { f ->
                        FolderFilterPill(
                            label = "${f.name} ${f.count}",
                            selected = selectedFolder == f.name,
                            onClick = {
                                if (selectedFolder != f.name) {
                                    selectedFolder = f.name
                                    scope.launch { listState.scrollToItem(0) }
                                    loadNotes(manual = false, query = notesQuery, folder = f.name)
                                }
                            },
                        )
                    }
                }
            }
            if (isScrolledDown) {
                HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
            }
        } else if (subTab == 3) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 10.dp, bottom = 8.dp),
            ) {
                InlineSearchField(
                    value = devlogQuery,
                    placeholder = "搜索开发日志关键词…",
                    onValueChange = { devlogQuery = it },
                    onSubmit = {
                        scope.launch { listState.scrollToItem(0) }
                        loadDevlogs(manual = false, query = devlogQuery)
                    },
                    onClear = {
                        devlogQuery = ""
                        scope.launch { listState.scrollToItem(0) }
                        loadDevlogs(manual = false, query = "")
                    },
                )
            }
            if (isScrolledDown) {
                HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
            }
        } else {
            Spacer(modifier = Modifier.height(6.dp))
        }

        val isPullRefreshing = when (subTab) {
            0 -> inboxLoading
            1 -> dailyLoading
            2 -> notesLoading
            else -> devlogLoading
        }
        DaymarkPullRefresh(
            isRefreshing = isPullRefreshing,
            onRefresh = { loadCurrent(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = isPullRefreshing,
                skeleton = {
                    when (subTab) {
                        0 -> InboxSkeletonList()
                        1 -> DailyFullPageSkeleton()
                        2 -> NotesFullPageSkeleton()
                        else -> DevlogSkeletonList(rowCount = 7)
                    }
                },
                content = {
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(top = 6.dp, bottom = 20.dp),
            ) {
            when (subTab) {
                // ---------------- 收件箱 ----------------
                0 -> {
                    if (!inboxLive && inboxLoadedOnce) {
                        item {
                            Text(
                                text = "当前处于离线缓存，新增记录将在恢复连接后自动同步",
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.warnAmber,
                                modifier = Modifier.padding(horizontal = 20.dp, vertical = 8.dp),
                            )
                        }
                    }

                    if (inboxItems.isEmpty()) {
                        item {
                            EmptyStateView(
                                icon = Icons.Outlined.Inbox,
                                title = "收件箱已清空",
                                subtitle = "电脑转发、系统分享和下方速记都会集中在这里整理",
                            )
                        }
                    } else {
                        val grouped = inboxItems.groupBy { Formatters.dateBucket(it.createdAt) }
                        listOf("今天", "昨天", "更早").forEach { bucket ->
                            val rows = grouped[bucket].orEmpty()
                            if (rows.isNotEmpty()) {
                                item(key = "hdr-$bucket") {
                                    MinimalSectionTitle(title = bucket, count = rows.size)
                                }
                                itemsIndexed(
                                    items = rows,
                                    key = { _, item -> "inbox-${item.id}" },
                                ) { idx, item ->
                                    Surface(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .padding(horizontal = 16.dp),
                                        shape = groupedRowShape(idx, rows.size, 16.dp),
                                        color = sem.cardSurface,
                                        shadowElevation = 0.dp,
                                    ) {
                                        Column {
                                            if (idx > 0) HairlineDivider(startIndent = 64.dp, endIndent = 16.dp)
                                            SwipeableInboxRow(
                                                item = item,
                                                onClick = { selectedInbox = item },
                                                onConvertTodo = { performInboxAction(item, "todo") },
                                                onArchive = { performInboxAction(item, "archive") },
                                                onCopy = {
                                                    val full = buildString {
                                                        append(item.title)
                                                        val body = Formatters.distinctBody(item.title, item.body)
                                                        if (body.isNotEmpty()) {
                                                            append("\n")
                                                            append(body)
                                                        }
                                                    }
                                                    copyText(full)
                                                },
                                                onDelete = { performInboxAction(item, "delete") },
                                            )
                                        }
                                    }
                                }
                            }
                        }
                        item(key = "inbox-footer") {
                            PaginationFooter(
                                hasMore = inboxHasMore,
                                loadingMore = inboxLoadingMore,
                                error = inboxMoreError,
                                itemCount = inboxItems.size,
                                totalCount = inboxTotal,
                                minDoneHintCount = 6,
                                onLoadMore = { loadMoreInbox() },
                            )
                        }
                    }
                }

                // ---------------- 日报速记 ----------------
                1 -> {
                    item {
                        MinimalSectionTitle(title = "今日记录")
                        GroupedListCard {
                            Column(modifier = Modifier.padding(horizontal = 16.dp, vertical = 14.dp)) {
                                Box(modifier = Modifier.fillMaxWidth()) {
                                    if (dailyTitle.isEmpty()) {
                                        Text(
                                            text = "主题（可选）",
                                            style = MaterialTheme.typography.titleMedium,
                                            color = sem.inkTertiary,
                                        )
                                    }
                                    BasicTextField(
                                        value = dailyTitle,
                                        onValueChange = { dailyTitle = it.take(80) },
                                        singleLine = true,
                                        textStyle = MaterialTheme.typography.titleMedium.copy(color = sem.inkPrimary),
                                        cursorBrush = SolidColor(sem.inkPrimary),
                                        modifier = Modifier.fillMaxWidth(),
                                    )
                                }

                                HorizontalDivider(
                                    modifier = Modifier.padding(vertical = 12.dp),
                                    thickness = 0.5.dp,
                                    color = sem.divider,
                                )

                                Box(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .height(168.dp),
                                ) {
                                    if (dailyContent.isEmpty()) {
                                        Text(
                                            text = "写下今天完成、推进或遇到的问题…\n保存后会同步到电脑端今日工作记录与周报素材",
                                            style = MaterialTheme.typography.bodyLarge,
                                            color = sem.inkTertiary,
                                        )
                                    }
                                    BasicTextField(
                                        value = dailyContent,
                                        onValueChange = { dailyContent = it },
                                        textStyle = MaterialTheme.typography.bodyLarge.copy(
                                            color = sem.inkPrimary,
                                            lineHeight = 24.sp,
                                        ),
                                        cursorBrush = SolidColor(sem.inkPrimary),
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                }

                                Spacer(modifier = Modifier.height(8.dp))

                                // 快捷句首标签，减少手机端打字成本
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    DAILY_PREFIXES.forEach { prefix ->
                                        Surface(
                                            onClick = {
                                                dailyContent = when {
                                                    dailyContent.isEmpty() -> prefix
                                                    dailyContent.endsWith("\n") -> dailyContent + prefix
                                                    else -> "$dailyContent\n$prefix"
                                                }
                                            },
                                            shape = RoundedCornerShape(99.dp),
                                            color = sem.iconWell,
                                        ) {
                                            Text(
                                                text = prefix.removeSuffix("："),
                                                style = MaterialTheme.typography.labelMedium,
                                                color = sem.inkSecondary,
                                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                                            )
                                        }
                                    }
                                }
                            }
                        }

                        Spacer(modifier = Modifier.height(14.dp))

                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 16.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = if (dailyContent.isNotEmpty()) "${dailyContent.trim().length} 字" else "断网时自动暂存，连网补传",
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = sem.inkTertiary,
                                modifier = Modifier.padding(start = 6.dp),
                            )
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Surface(
                                    onClick = { showVoiceCapture = true },
                                    shape = RoundedCornerShape(12.dp),
                                    color = sem.cardSurface,
                                    modifier = Modifier.size(46.dp),
                                ) {
                                    Box(contentAlignment = Alignment.Center) {
                                        Icon(
                                            imageVector = Icons.Outlined.Mic,
                                            contentDescription = "语音记日报",
                                            tint = sem.inkPrimary,
                                            modifier = Modifier.size(20.dp),
                                        )
                                    }
                                }
                                Button(
                                    onClick = {
                                        val c = dailyContent.trim()
                                        if (c.isEmpty()) return@Button
                                        scope.launch {
                                            busy = true
                                            when (val r = repository.createDaily(c, dailyTitle.trim())) {
                                                is AppResult.Success -> {
                                                    dailyTitle = ""
                                                    dailyContent = ""
                                                    onNotify(r.data)
                                                    loadCurrent(manual = false)
                                                }
                                                is AppResult.Failure -> onNotify(r.message)
                                            }
                                            busy = false
                                        }
                                    },
                                    enabled = dailyContent.isNotBlank() && !busy,
                                    shape = RoundedCornerShape(12.dp),
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = sem.inkPrimary,
                                        contentColor = MaterialTheme.colorScheme.background,
                                    ),
                                    modifier = Modifier.height(46.dp),
                                ) {
                                    Text(if (busy) "正在保存…" else "记入今日日报", style = MaterialTheme.typography.labelLarge)
                                }
                            }
                        }
                    }
                    if (dailyEntries.isNotEmpty()) {
                        item(key = "daily-today-hdr") {
                            MinimalSectionTitle(title = "今日已记", count = dailyEntries.size)
                        }
                        item(key = "daily-today-card") {
                            GroupedListCard {
                                dailyEntries.forEachIndexed { idx, entry ->
                                    if (idx > 0) HairlineDivider()
                                    Column(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .clickable { copyText(entry.content) }
                                            .padding(horizontal = 16.dp, vertical = 13.dp),
                                        verticalArrangement = Arrangement.spacedBy(4.dp),
                                    ) {
                                        Row(
                                            modifier = Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.SpaceBetween,
                                        ) {
                                            Text(
                                                text = entry.title.ifBlank { if (entry.source == "git") "Git 提交" else "手动速记" },
                                                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
                                                color = sem.inkPrimary,
                                                maxLines = 1,
                                                overflow = TextOverflow.Ellipsis,
                                                modifier = Modifier.weight(1f),
                                            )
                                            if (entry.createdAt > 0L) {
                                                Spacer(modifier = Modifier.width(8.dp))
                                                Text(
                                                    text = Formatters.relativeTime(entry.createdAt),
                                                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                                                    color = sem.inkTertiary,
                                                )
                                            }
                                        }
                                        Text(
                                            text = entry.content,
                                            style = MaterialTheme.typography.bodyMedium,
                                            color = sem.inkSecondary,
                                            maxLines = 3,
                                            overflow = TextOverflow.Ellipsis,
                                        )
                                    }
                                }
                            }
                        }
                    }
                }

                // ---------------- 笔记浏览 / 全文搜索 / 离线收藏（分页懒加载） ----------------
                2 -> {
                    val favUidSet = favoriteNotes.map { it.uid }.toSet()
                    val displayNotes = if (selectedFolder == FOLDER_FAVORITES) {
                        val q = notesQuery.trim()
                        if (q.isBlank()) favoriteNotes else favoriteNotes.filter {
                            it.title.contains(q, ignoreCase = true) ||
                                it.excerpt.contains(q, ignoreCase = true) ||
                                it.folder.contains(q, ignoreCase = true)
                        }
                    } else {
                        notes.map { it.copy(isOfflineFavorite = favUidSet.contains(it.uid)) }
                    }

                    if (displayNotes.isEmpty()) {
                        item(key = "notes-empty") {
                            EmptyStateView(
                                icon = Icons.Outlined.Description,
                                title = when {
                                    selectedFolder == FOLDER_FAVORITES -> "暂无离线收藏笔记"
                                    notesQuery.isNotBlank() -> "未找到匹配笔记"
                                    else -> "暂无笔记"
                                },
                                subtitle = when {
                                    selectedFolder == FOLDER_FAVORITES -> "进入笔记详情点击右上角书签，即可离线随时阅读"
                                    notesQuery.isNotBlank() -> "换个关键词试试，或切换全部分组"
                                    else -> "电脑端创建的 Markdown 笔记会自动同步至此查阅"
                                },
                            )
                        }
                    } else {
                        item(key = "notes-hdr") {
                            MinimalSectionTitle(
                                title = when {
                                    selectedFolder == FOLDER_FAVORITES -> "离线收藏"
                                    selectedFolder.isNotBlank() -> selectedFolder
                                    notesQuery.isNotBlank() -> "搜索结果"
                                    else -> "全部笔记"
                                },
                                count = if (selectedFolder == FOLDER_FAVORITES) displayNotes.size else noteTotal.coerceAtLeast(displayNotes.size),
                            )
                        }
                        itemsIndexed(
                            items = displayNotes,
                            key = { _, n -> "note-${n.uid}" },
                        ) { idx, note ->
                            Surface(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 16.dp),
                                shape = groupedRowShape(idx, displayNotes.size, 16.dp),
                                color = sem.cardSurface,
                                shadowElevation = 0.dp,
                            ) {
                                Column {
                                    if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                                    NoteSummaryRow(
                                        note = note,
                                        onClick = { onOpenNote(note) },
                                    )
                                }
                            }
                        }
                        if (selectedFolder != FOLDER_FAVORITES) {
                            item(key = "notes-footer") {
                                PaginationFooter(
                                    hasMore = notesHasMore,
                                    loadingMore = notesLoadingMore,
                                    error = notesMoreError,
                                    itemCount = displayNotes.size,
                                    totalCount = noteTotal,
                                    minDoneHintCount = 6,
                                    onLoadMore = { loadMoreNotes() },
                                )
                            }
                        }
                    }
                }

                // ---------------- 开发日志（搜索栏已吸顶） ----------------
                3 -> {
                    if (devlogs.isEmpty()) {
                        item {
                            EmptyStateView(
                                icon = Icons.Outlined.AutoStories,
                                title = if (devlogQuery.isNotBlank()) "未找到相关日志" else "暂无开发日志",
                                subtitle = if (devlogQuery.isNotBlank()) "尝试更换搜索关键词" else "电脑端生成或保存开发日志后，可在此随时查阅",
                            )
                        }
                    } else {
                        item(key = "devlog-hdr") {
                            MinimalSectionTitle(
                                title = if (devlogQuery.isNotBlank()) "搜索结果" else "全部日志",
                                count = devlogs.size,
                            )
                        }
                        itemsIndexed(
                            items = devlogs,
                            key = { _, entry -> "devlog-${entry.day}" },
                        ) { idx, entry ->
                            Surface(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 16.dp),
                                shape = groupedRowShape(idx, devlogs.size, 16.dp),
                                color = sem.cardSurface,
                                shadowElevation = 0.dp,
                            ) {
                                Column {
                                    if (idx > 0) HairlineDivider(startIndent = 74.dp, endIndent = 16.dp)
                                    DevlogRow(
                                        entry = entry,
                                        onClick = { selectedDevlog = entry },
                                    )
                                }
                            }
                        }
                        item(key = "devlog-footer") {
                            PaginationFooter(
                                hasMore = devlogHasMore,
                                loadingMore = devlogLoadingMore,
                                error = devlogMoreError,
                                itemCount = devlogs.size,
                                minDoneHintCount = 6,
                                onLoadMore = { loadMoreDevlogs() },
                            )
                        }
                    }
                }
            }
        }
                },
            )
        }

        // 收件箱底部极简悬浮输入栏（语音入口放在大拇指顺手位置）
        if (subTab == 0) {
            FloatingInputBar(
                value = inboxDraft,
                onValueChange = { inboxDraft = it },
                placeholder = "随手记一条灵感或摘录进收件箱",
                actionIcon = Icons.AutoMirrored.Rounded.Send,
                actionContentDescription = "存入收件箱",
                actionTint = if (inboxDraft.isNotBlank()) sem.linkBlue else sem.inkTertiary,
                leadingContent = {
                    Box(
                        modifier = Modifier
                            .size(30.dp)
                            .clip(RoundedCornerShape(99.dp))
                            .clickable { showVoiceCapture = true },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.Mic,
                            contentDescription = "语音速记",
                            tint = sem.inkSecondary,
                            modifier = Modifier.size(19.dp),
                        )
                    }
                },
                onActionClick = { submitInboxDraft() },
                onSubmit = { submitInboxDraft() },
            )
        }
    }

    if (showVoiceCapture) {
        VoiceCaptureSheet(
            repository = repository,
            initialTarget = if (subTab == 1) "daily" else "auto",
            onDismiss = { showVoiceCapture = false },
            onCommitted = { target, msg ->
                showVoiceCapture = false
                onNotify(msg)
                when (target) {
                    "inbox" -> if (subTab == 0) loadCurrent()
                    "daily" -> if (subTab == 1) loadCurrent()
                    "note" -> if (subTab == 2) loadNotes()
                }
            },
            onNotify = onNotify,
        )
    }

    // ---- 收件箱详情底部弹窗 ----
    selectedInbox?.let { item ->
        InboxDetailSheet(
            item = item,
            onDismiss = { selectedInbox = null },
            onConvertTodo = {
                selectedInbox = null
                performInboxAction(item, "todo")
            },
            onCopy = {
                val full = buildString {
                    append(item.title)
                    val body = Formatters.distinctBody(item.title, item.body)
                    if (body.isNotEmpty()) {
                        append("\n\n")
                        append(body)
                    }
                }
                copyText(full)
            },
            onArchive = {
                selectedInbox = null
                performInboxAction(item, "archive")
            },
            onDelete = {
                selectedInbox = null
                performInboxAction(item, "delete")
            },
        )
    }

    // ---- 开发日志阅读底部弹窗 ----
    selectedDevlog?.let { entry ->
        DevlogReaderSheet(
            entry = entry,
            repository = repository,
            onDismiss = { selectedDevlog = null },
            onCopy = { full -> copyText(full) },
        )
    }
}

@Composable
private fun InlineSearchField(
    value: String,
    placeholder: String,
    onValueChange: (String) -> Unit,
    onSubmit: () -> Unit,
    onClear: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp),
        shape = RoundedCornerShape(14.dp),
        color = sem.cardSurface,
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(44.dp)
                .padding(horizontal = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = Icons.Outlined.Search,
                contentDescription = null,
                tint = sem.inkTertiary,
                modifier = Modifier.size(18.dp),
            )
            Spacer(modifier = Modifier.width(8.dp))
            Box(modifier = Modifier.weight(1f)) {
                if (value.isEmpty()) {
                    Text(
                        text = placeholder,
                        style = MaterialTheme.typography.bodyMedium,
                        color = sem.inkTertiary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                BasicTextField(
                    value = value,
                    onValueChange = onValueChange,
                    singleLine = true,
                    textStyle = MaterialTheme.typography.bodyMedium.copy(color = sem.inkPrimary),
                    cursorBrush = SolidColor(sem.inkPrimary),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { onSubmit() }),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            if (value.isNotEmpty()) {
                IconButton(
                    onClick = onClear,
                    modifier = Modifier.size(32.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "清空搜索",
                        tint = sem.inkTertiary,
                        modifier = Modifier.size(16.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun FolderFilterPill(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        onClick = onClick,
        shape = RoundedCornerShape(99.dp),
        color = if (selected) sem.inkPrimary else sem.cardSurface,
    ) {
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium.copy(
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                fontFeatureSettings = "tnum",
            ),
            color = if (selected) MaterialTheme.colorScheme.background else sem.inkSecondary,
            maxLines = 1,
            modifier = Modifier.padding(horizontal = 13.dp, vertical = 7.dp),
        )
    }
}

@Composable
private fun NoteSummaryRow(
    note: NoteSummary,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val snippet = remember(note.excerpt) { Formatters.stripMarkdownSnippet(note.excerpt) }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (note.pinned) {
                Icon(
                    imageVector = Icons.Outlined.PushPin,
                    contentDescription = "置顶",
                    tint = sem.warnAmber,
                    modifier = Modifier
                        .padding(end = 5.dp)
                        .size(14.dp),
                )
            }
            Text(
                text = note.title,
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (note.isOfflineFavorite) {
                Spacer(modifier = Modifier.width(6.dp))
                Icon(
                    imageVector = Icons.Rounded.Bookmark,
                    contentDescription = "已离线收藏",
                    tint = sem.linkBlue,
                    modifier = Modifier.size(15.dp),
                )
            }
            if (note.updatedAt > 0L) {
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = Formatters.relativeTime(note.updatedAt),
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
        if (snippet.isNotBlank()) {
            Text(
                text = snippet,
                style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                color = sem.inkSecondary,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
        }
        if (note.folder.isNotBlank() || note.tags.isNotEmpty() || note.wordCount > 0) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                if (note.folder.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(99.dp),
                        color = sem.iconWell,
                    ) {
                        Text(
                            text = note.folder,
                            style = MaterialTheme.typography.labelSmall,
                            color = sem.inkSecondary,
                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.5.dp),
                        )
                    }
                }
                note.tags.take(3).forEach { tag ->
                    Text(
                        text = "#$tag",
                        style = MaterialTheme.typography.labelSmall,
                        color = sem.inkTertiary,
                    )
                }
                if (note.wordCount > 0) {
                    Spacer(modifier = Modifier.weight(1f))
                    Text(
                        text = "${note.wordCount} 字",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkTertiary,
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SwipeableInboxRow(
    item: InboxItem,
    onClick: () -> Unit,
    onConvertTodo: () -> Unit,
    onArchive: () -> Unit,
    onCopy: () -> Unit,
    onDelete: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    var menuOpen by remember { mutableStateOf(false) }
    val distinctBody = remember(item.title, item.body) { Formatters.distinctBody(item.title, item.body) }
    val sourceMeta = remember(item.source) { Formatters.sourceMeta(item.source) }

    val dismissState = rememberSwipeToDismissBoxState(
        confirmValueChange = { value ->
            when (value) {
                SwipeToDismissBoxValue.StartToEnd -> {
                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                    onConvertTodo()
                    false
                }
                SwipeToDismissBoxValue.EndToStart -> {
                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                    onArchive()
                    false
                }
                SwipeToDismissBoxValue.Settled -> false
            }
        },
        positionalThreshold = { totalDistance -> totalDistance * 0.34f },
    )

    SwipeToDismissBox(
        state = dismissState,
        backgroundContent = {
            val dir = dismissState.dismissDirection
            val bg by animateColorAsState(
                targetValue = when (dir) {
                    SwipeToDismissBoxValue.StartToEnd -> sem.linkBlueSoft
                    SwipeToDismissBoxValue.EndToStart -> sem.warnAmberSoft
                    SwipeToDismissBoxValue.Settled -> Color.Transparent
                },
                animationSpec = tween(DaymarkMotion.PRESS_MS),
                label = "swipeBg",
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(bg)
                    .padding(horizontal = 22.dp),
                contentAlignment = when (dir) {
                    SwipeToDismissBoxValue.StartToEnd -> Alignment.CenterStart
                    else -> Alignment.CenterEnd
                },
            ) {
                when (dir) {
                    SwipeToDismissBoxValue.StartToEnd -> {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Icon(Icons.Outlined.CheckBox, contentDescription = null, tint = sem.linkBlue, modifier = Modifier.size(20.dp))
                            Text("转待办", style = MaterialTheme.typography.labelLarge, color = sem.linkBlue)
                        }
                    }
                    SwipeToDismissBoxValue.EndToStart -> {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text("归档", style = MaterialTheme.typography.labelLarge, color = sem.warnAmber)
                            Icon(Icons.Outlined.Archive, contentDescription = null, tint = sem.warnAmber, modifier = Modifier.size(20.dp))
                        }
                    }
                    SwipeToDismissBoxValue.Settled -> Unit
                }
            }
        },
        content = {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(sem.cardSurface)
                    .clickable(onClick = onClick)
                    .padding(start = 16.dp, end = 6.dp, top = 13.dp, bottom = 13.dp),
                verticalAlignment = Alignment.Top,
            ) {
                IconSquircle(
                    icon = sourceMeta.icon,
                    contentDescription = sourceMeta.label,
                    modifier = Modifier.padding(top = 2.dp),
                )

                Spacer(modifier = Modifier.width(12.dp))

                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    Text(
                        text = item.title.ifBlank { distinctBody.ifBlank { "未命名记录" } },
                        style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                        color = sem.inkPrimary,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    if (distinctBody.isNotEmpty()) {
                        Text(
                            text = distinctBody,
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkSecondary,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    Text(
                        text = "${sourceMeta.label} · ${Formatters.relativeTime(item.createdAt)}",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkTertiary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.padding(top = 2.dp),
                    )
                }

                Box {
                    IconButton(
                        onClick = { menuOpen = true },
                        modifier = Modifier.size(44.dp),
                    ) {
                        Icon(
                            Icons.Outlined.MoreHoriz,
                            contentDescription = "更多操作",
                            tint = sem.inkTertiary,
                            modifier = Modifier.size(20.dp),
                        )
                    }
                    DropdownMenu(
                        expanded = menuOpen,
                        onDismissRequest = { menuOpen = false },
                        containerColor = sem.cardSurface,
                    ) {
                        DropdownMenuItem(
                            text = { Text("转为待办", color = sem.inkPrimary) },
                            leadingIcon = { Icon(Icons.Outlined.CheckBox, contentDescription = null, tint = sem.linkBlue, modifier = Modifier.size(19.dp)) },
                            onClick = {
                                menuOpen = false
                                onConvertTodo()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("复制内容", color = sem.inkPrimary) },
                            leadingIcon = { Icon(Icons.Outlined.ContentCopy, contentDescription = null, tint = sem.inkSecondary, modifier = Modifier.size(19.dp)) },
                            onClick = {
                                menuOpen = false
                                onCopy()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("归档", color = sem.inkPrimary) },
                            leadingIcon = { Icon(Icons.Outlined.Archive, contentDescription = null, tint = sem.warnAmber, modifier = Modifier.size(19.dp)) },
                            onClick = {
                                menuOpen = false
                                onArchive()
                            },
                        )
                        DropdownMenuItem(
                            text = { Text("删除", color = sem.offlineRed) },
                            leadingIcon = { Icon(Icons.Outlined.Delete, contentDescription = null, tint = sem.offlineRed, modifier = Modifier.size(19.dp)) },
                            onClick = {
                                menuOpen = false
                                onDelete()
                            },
                        )
                    }
                }
            }
        },
    )
}

@Composable
private fun DevlogRow(
    entry: DevlogEntry,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val parts = entry.day.split("-")
    val monthText = parts.getOrNull(1)?.toIntOrNull()?.let { "${it}月" }.orEmpty()
    val dayText = parts.getOrNull(2) ?: entry.day
    val snippet = remember(entry.content) { Formatters.stripMarkdownSnippet(entry.content) }

    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(start = 16.dp, end = 12.dp, top = 13.dp, bottom = 13.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(46.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(sem.iconWell),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center,
            ) {
                if (monthText.isNotEmpty()) {
                    Text(
                        text = monthText,
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                            lineHeight = 11.sp,
                            fontFeatureSettings = "tnum",
                        ),
                        color = sem.inkSecondary,
                    )
                }
                Text(
                    text = dayText,
                    style = MaterialTheme.typography.titleMedium.copy(
                        fontWeight = FontWeight.SemiBold,
                        lineHeight = 19.sp,
                        fontFeatureSettings = "tnum",
                    ),
                    color = sem.inkPrimary,
                )
            }
        }

        Spacer(modifier = Modifier.width(12.dp))

        Column(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(3.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = entry.title.ifBlank { "${entry.day} 开发日志" },
                    style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                    color = sem.inkPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f),
                )
                if (entry.wordCount > 0) {
                    Text(
                        text = "${entry.wordCount} 字",
                        style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkTertiary,
                    )
                }
            }
            if (snippet.isNotEmpty()) {
                Text(
                    text = snippet,
                    style = MaterialTheme.typography.bodySmall.copy(lineHeight = 18.sp),
                    color = sem.inkSecondary,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }

        Spacer(modifier = Modifier.width(4.dp))

        Icon(
            Icons.AutoMirrored.Rounded.KeyboardArrowRight,
            contentDescription = null,
            tint = sem.inkTertiary,
            modifier = Modifier.size(20.dp),
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun InboxDetailSheet(
    item: InboxItem,
    onDismiss: () -> Unit,
    onConvertTodo: () -> Unit,
    onCopy: () -> Unit,
    onArchive: () -> Unit,
    onDelete: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val sourceMeta = remember(item.source) { Formatters.sourceMeta(item.source) }
    val distinctBody = remember(item.title, item.body) { Formatters.distinctBody(item.title, item.body) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = sem.cardSurface,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .padding(horizontal = 20.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                IconSquircle(icon = sourceMeta.icon, size = 34.dp, iconSize = 18.dp)
                Column {
                    Text(
                        text = sourceMeta.label,
                        style = MaterialTheme.typography.labelLarge,
                        color = sem.inkPrimary,
                    )
                    Text(
                        text = Formatters.exactDateTime(item.createdAt),
                        style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkSecondary,
                    )
                }
            }

            SelectionContainer {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(14.dp))
                        .background(MaterialTheme.colorScheme.background)
                        .padding(16.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = item.title.ifBlank { "未命名记录" },
                        style = MaterialTheme.typography.titleMedium,
                        color = sem.inkPrimary,
                    )
                    if (distinctBody.isNotEmpty()) {
                        Text(
                            text = distinctBody,
                            style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 22.sp),
                            color = sem.inkSecondary,
                        )
                    }
                }
            }

            // 主操作：转为待办
            SheetActionButton(
                icon = Icons.Outlined.CheckBox,
                label = "转为今日待办",
                tint = MaterialTheme.colorScheme.background,
                containerColor = sem.inkPrimary,
                onClick = onConvertTodo,
                modifier = Modifier.fillMaxWidth(),
            )

            // 次要操作三列
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                SheetActionButton(
                    icon = Icons.Outlined.ContentCopy,
                    label = "复制",
                    onClick = onCopy,
                    modifier = Modifier.weight(1f),
                )
                SheetActionButton(
                    icon = Icons.Outlined.Archive,
                    label = "归档",
                    tint = sem.warnAmber,
                    containerColor = sem.warnAmberSoft,
                    onClick = onArchive,
                    modifier = Modifier.weight(1f),
                )
                SheetActionButton(
                    icon = Icons.Outlined.Delete,
                    label = "删除",
                    tint = sem.offlineRed,
                    containerColor = sem.offlineRedSoft,
                    onClick = onDelete,
                    modifier = Modifier.weight(1f),
                )
            }
            Spacer(modifier = Modifier.height(10.dp))
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DevlogReaderSheet(
    entry: DevlogEntry,
    repository: CompanionRepository,
    onDismiss: () -> Unit,
    onCopy: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    var detail by remember(entry.day) { mutableStateOf(entry) }
    var loadingFull by remember(entry.day) { mutableStateOf(true) }
    var fullLoaded by remember(entry.day) { mutableStateOf(false) }

    LaunchedEffect(entry.day) {
        loadingFull = true
        when (val r = repository.fetchDevlogDetail(entry.day)) {
            is AppResult.Success -> {
                detail = r.data
                fullLoaded = true
            }
            is AppResult.Failure -> Unit
        }
        loadingFull = false
    }

    val metaLine = remember(detail.day, detail.wordCount) {
        if (detail.wordCount > 0) "${detail.day} · ${detail.wordCount} 字" else detail.day
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = sem.cardSurface,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .padding(horizontal = 20.dp, vertical = 4.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = metaLine,
                        style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                        color = sem.inkSecondary,
                    )
                    Text(
                        text = detail.title.ifBlank { "${detail.day} 开发日志" },
                        style = MaterialTheme.typography.titleLarge,
                        color = sem.inkPrimary,
                    )
                }
                IconButton(
                    onClick = { onCopy(detail.content) },
                    enabled = detail.content.isNotBlank(),
                    modifier = Modifier.size(48.dp),
                ) {
                    Icon(Icons.Outlined.ContentCopy, contentDescription = "复制全文", tint = sem.inkSecondary, modifier = Modifier.size(20.dp))
                }
            }

            if (loadingFull) {
                LinearProgressIndicator(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(2.dp)
                        .clip(RoundedCornerShape(99.dp)),
                    color = sem.inkPrimary,
                    trackColor = sem.divider,
                )
            } else {
                HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
            }

            SelectionContainer {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(360.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (detail.content.isBlank() && loadingFull) {
                        DevlogArticleSkeleton(modifier = Modifier.padding(top = 6.dp))
                    } else if (detail.content.isBlank() && !loadingFull) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(220.dp),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = "暂无可展示的正文内容",
                                style = MaterialTheme.typography.bodyMedium,
                                color = sem.inkTertiary,
                            )
                        }
                    } else {
                        MarkdownText(
                            markdown = detail.content,
                            onCopyCode = { code -> onCopy(code) },
                        )
                        if (!loadingFull && !fullLoaded && detail.wordCount > detail.content.length + 12) {
                            Spacer(modifier = Modifier.height(6.dp))
                            Text(
                                text = "当前显示摘要，重启电脑端后可阅读全文",
                                style = MaterialTheme.typography.bodySmall,
                                color = sem.inkTertiary,
                            )
                        }
                    }
                    Spacer(modifier = Modifier.height(12.dp))
                }
            }
        }
    }
}
