package com.daymark.companion.ui.records

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.animation.core.animateFloatAsState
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
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.FormatListBulleted
import androidx.compose.material.icons.outlined.BookmarkBorder
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.rounded.Bookmark
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.data.repository.CompanionRepository
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.domain.model.NoteDetail
import com.daymark.companion.domain.model.NoteSummary
import com.daymark.companion.ui.components.DaymarkPullRefresh
import com.daymark.companion.ui.components.DaymarkSheetScaffold
import com.daymark.companion.ui.components.EmptyStateView
import com.daymark.companion.ui.components.Formatters
import com.daymark.companion.ui.components.HairlineDivider
import com.daymark.companion.ui.components.MarkdownBlockView
import com.daymark.companion.ui.components.MdBlock
import com.daymark.companion.ui.components.NoteDetailFullPageSkeleton
import com.daymark.companion.ui.components.SkeletonCrossfade
import com.daymark.companion.ui.components.parseMarkdownBlocks
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private data class OutlineEntry(
    val blockIndex: Int,
    val level: Int,
    val title: String,
)

/**
 * 独立全屏「笔记详情页」：
 * - 支持正文按需懒加载、LazyColumn 按块虚拟化渲染（长篇技术文档同样流畅）；
 * - 顶部固定返回栏，上滑后渐显标题；右侧提供目录跳转、离线收藏书签与一键复制；
 * - 支持下拉刷新同步电脑端最新内容，若已离线收藏自动刷新本地缓存。
 */
@Composable
fun NoteDetailScreen(
    summary: NoteSummary,
    repository: CompanionRepository,
    onBack: () -> Unit,
    onNotify: (String) -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val listState = rememberLazyListState()

    var detail by remember(summary.uid) { mutableStateOf<NoteDetail?>(null) }
    var loading by remember(summary.uid) { mutableStateOf(true) }
    var errorMsg by remember(summary.uid) { mutableStateOf("") }
    var favorited by remember(summary.uid) { mutableStateOf(summary.isOfflineFavorite) }
    var showOutline by remember { mutableStateOf(false) }
    var loadGen by remember { mutableIntStateOf(0) }

    fun copyText(txt: String, hint: String = "已复制到剪贴板") {
        val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("daymark_note", txt))
        onNotify(hint)
    }

    fun load(manual: Boolean = false) {
        val gen = ++loadGen
        scope.launch {
            loading = true
            errorMsg = ""
            val (fetched, isFav) = coroutineScope {
                val minShimmer = if (manual) async { delay(680L) } else null
                val r = repository.fetchNoteDetail(summary.uid)
                val fav = repository.isNoteFavorited(summary.uid)
                minShimmer?.await()
                r to fav
            }
            if (gen != loadGen) return@launch
            favorited = isFav
            when (fetched) {
                is AppResult.Success -> {
                    detail = fetched.data
                    if (manual) onNotify("笔记已更新")
                }
                is AppResult.Failure -> {
                    errorMsg = fetched.message
                    if (manual) onNotify(fetched.message)
                }
            }
            loading = false
        }
    }

    LaunchedEffect(summary.uid) {
        load(manual = false)
    }

    val blocks = remember(detail?.body) {
        val body = detail?.body.orEmpty()
        if (body.isBlank()) emptyList() else parseMarkdownBlocks(body)
    }
    val outline = remember(blocks) {
        blocks.mapIndexedNotNull { idx, b ->
            if (b is MdBlock.Heading) OutlineEntry(idx, b.level, b.text) else null
        }
    }

    val scrolledPastHeader by remember {
        derivedStateOf {
            listState.firstVisibleItemIndex > 0 || listState.firstVisibleItemScrollOffset > 140
        }
    }
    val showTopDivider by remember {
        derivedStateOf {
            listState.firstVisibleItemIndex > 0 || listState.firstVisibleItemScrollOffset > 10
        }
    }
    val topTitleAlpha by animateFloatAsState(
        targetValue = if (scrolledPastHeader) 1f else 0f,
        animationSpec = tween(durationMillis = DaymarkMotion.STATE_MS, easing = DaymarkMotion.EaseOut),
        label = "noteTopTitleAlpha",
    )

    val title = detail?.title ?: summary.title
    val folder = detail?.folder ?: summary.folder
    val tags = detail?.tags ?: summary.tags
    val wordCount = detail?.wordCount ?: summary.wordCount
    val updatedAt = detail?.updatedAt ?: summary.updatedAt
    val metaLine = buildList {
        if (folder.isNotBlank()) add(folder)
        if (wordCount > 0) add("$wordCount 字")
        if (updatedAt > 0L) add(Formatters.relativeTime(updatedAt))
    }.joinToString(" · ")

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(sem.cardSurface)
            .statusBarsPadding()
            .navigationBarsPadding(),
    ) {
        // 顶部固定阅读工具栏
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 6.dp, vertical = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = onBack, modifier = Modifier.size(44.dp)) {
                Icon(
                    imageVector = Icons.AutoMirrored.Rounded.ArrowBack,
                    contentDescription = "返回",
                    tint = sem.inkPrimary,
                )
            }
            Text(
                text = title,
                style = MaterialTheme.typography.titleMedium,
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier
                    .weight(1f)
                    .padding(horizontal = 4.dp)
                    .alpha(topTitleAlpha),
            )
            if (outline.size >= 2) {
                IconButton(
                    onClick = { showOutline = true },
                    modifier = Modifier.size(44.dp),
                ) {
                    Icon(
                        imageVector = Icons.AutoMirrored.Rounded.FormatListBulleted,
                        contentDescription = "文章目录",
                        tint = sem.inkSecondary,
                        modifier = Modifier.size(21.dp),
                    )
                }
            }
            IconButton(
                onClick = {
                    val cur = detail ?: return@IconButton
                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    scope.launch {
                        val nowFav = repository.toggleNoteFavorite(cur)
                        favorited = nowFav
                        onNotify(if (nowFav) "已收藏到本地，断网也可阅读" else "已取消离线收藏")
                    }
                },
                enabled = detail != null,
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = if (favorited) Icons.Rounded.Bookmark else Icons.Outlined.BookmarkBorder,
                    contentDescription = if (favorited) "取消离线收藏" else "离线收藏",
                    tint = if (favorited) sem.linkBlue else sem.inkSecondary,
                    modifier = Modifier.size(21.dp),
                )
            }
            IconButton(
                onClick = { detail?.body?.let { copyText(it, "已复制笔记全文") } },
                enabled = !detail?.body.isNullOrBlank(),
                modifier = Modifier.size(44.dp),
            ) {
                Icon(
                    imageVector = Icons.Outlined.ContentCopy,
                    contentDescription = "复制正文",
                    tint = sem.inkSecondary,
                    modifier = Modifier.size(20.dp),
                )
            }
        }
        if (showTopDivider) {
            HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
        }

        DaymarkPullRefresh(
            isRefreshing = loading,
            onRefresh = { load(manual = true) },
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
        ) {
            SkeletonCrossfade(
                showSkeleton = loading,
                skeleton = { NoteDetailFullPageSkeleton() },
                content = {
                    when {
                        detail == null -> EmptyStateView(
                            icon = Icons.Outlined.Description,
                            title = "无法加载笔记正文",
                            subtitle = errorMsg.ifBlank { "下拉刷新重试，或检查电脑连接状态" },
                        )
                        else -> SelectionContainer {
                            LazyColumn(
                                state = listState,
                                modifier = Modifier.fillMaxSize(),
                                contentPadding = PaddingValues(
                                    start = 20.dp,
                                    end = 20.dp,
                                    top = 14.dp,
                                    bottom = 52.dp,
                                ),
                                verticalArrangement = Arrangement.spacedBy(11.dp),
                            ) {
                                // 笔记头部信息（标题、分组/字数/时间、标签）
                                item(key = "note-header") {
                                    Column(
                                        modifier = Modifier.fillMaxWidth(),
                                        verticalArrangement = Arrangement.spacedBy(10.dp),
                                    ) {
                                        Row(
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                                        ) {
                                            if (metaLine.isNotBlank()) {
                                                Text(
                                                    text = metaLine,
                                                    style = MaterialTheme.typography.labelMedium.copy(
                                                        fontFeatureSettings = "tnum",
                                                    ),
                                                    color = sem.inkSecondary,
                                                )
                                            }
                                            if (favorited) {
                                                Surface(
                                                    shape = RoundedCornerShape(99.dp),
                                                    color = sem.linkBlue.copy(alpha = 0.12f),
                                                ) {
                                                    Text(
                                                        text = "离线已缓存",
                                                        style = MaterialTheme.typography.labelSmall.copy(
                                                            fontWeight = FontWeight.Medium,
                                                        ),
                                                        color = sem.linkBlue,
                                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                                                    )
                                                }
                                            }
                                        }
                                        Text(
                                            text = title,
                                            style = MaterialTheme.typography.headlineSmall.copy(
                                                fontSize = 23.sp,
                                                lineHeight = 31.sp,
                                                fontWeight = FontWeight.SemiBold,
                                            ),
                                            color = sem.inkPrimary,
                                        )
                                        if (tags.isNotEmpty()) {
                                            Row(
                                                modifier = Modifier
                                                    .fillMaxWidth()
                                                    .horizontalScroll(rememberScrollState()),
                                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                            ) {
                                                tags.forEach { tag ->
                                                    Surface(
                                                        shape = RoundedCornerShape(99.dp),
                                                        color = sem.iconWell,
                                                    ) {
                                                        Text(
                                                            text = "#$tag",
                                                            style = MaterialTheme.typography.labelSmall,
                                                            color = sem.inkSecondary,
                                                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp),
                                                        )
                                                    }
                                                }
                                            }
                                        }
                                        HorizontalDivider(
                                            modifier = Modifier.padding(top = 6.dp),
                                            thickness = 0.5.dp,
                                            color = sem.divider,
                                        )
                                    }
                                }

                                if (blocks.isEmpty()) {
                                    item(key = "note-empty-body") {
                                        Box(
                                            modifier = Modifier
                                                .fillMaxWidth()
                                                .padding(vertical = 48.dp),
                                            contentAlignment = Alignment.Center,
                                        ) {
                                            Text(
                                                text = "这篇笔记暂无正文内容",
                                                style = MaterialTheme.typography.bodyMedium,
                                                color = sem.inkTertiary,
                                            )
                                        }
                                    }
                                } else {
                                    itemsIndexed(
                                        items = blocks,
                                        key = { idx, _ -> "md-$idx" },
                                    ) { idx, block ->
                                        MarkdownBlockView(
                                            block = block,
                                            isFirst = idx == 0,
                                            compact = false,
                                            onCopyCode = { code -> copyText(code, "已复制代码段") },
                                            imageLoader = { url -> repository.loadNoteImage(url) },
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

    // 文章目录跳转抽屉
    if (showOutline) {
        DaymarkSheetScaffold(
            title = "笔记目录",
            subtitle = "共 ${outline.size} 个章节 · 点击快速定位",
            onDismiss = { showOutline = false },
        ) {
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                Column(modifier = Modifier.fillMaxWidth()) {
                    outline.forEachIndexed { idx, entry ->
                        if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                        val indent = ((entry.level - 1).coerceIn(0, 3) * 14).dp
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    showOutline = false
                                    scope.launch {
                                        // +1 因为 index 0 是 note-header
                                        listState.animateScrollToItem(entry.blockIndex + 1)
                                    }
                                }
                                .padding(
                                    start = 16.dp + indent,
                                    end = 16.dp,
                                    top = 12.dp,
                                    bottom = 12.dp,
                                ),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = entry.title,
                                style = if (entry.level <= 2) {
                                    MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Medium)
                                } else {
                                    MaterialTheme.typography.bodySmall
                                },
                                color = if (entry.level <= 2) sem.inkPrimary else sem.inkSecondary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                }
            }
        }
    }
}
