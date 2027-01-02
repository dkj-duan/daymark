package com.daymark.companion.ui.components

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.BrokenImage
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material.icons.outlined.ContentCopy
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.daymark.companion.ui.theme.LocalDaymarkSemantics

sealed class MdBlock {
    data class Heading(val level: Int, val text: String) : MdBlock()
    data class Paragraph(val text: String) : MdBlock()
    data class BulletItem(val text: String) : MdBlock()
    data class OrderedItem(val index: String, val text: String) : MdBlock()
    data class TaskItem(val checked: Boolean, val text: String) : MdBlock()
    data class Quote(val text: String) : MdBlock()
    data class CodeBlock(val language: String, val code: String) : MdBlock()
    data class Table(val headers: List<String>, val rows: List<List<String>>) : MdBlock()
    data class Image(val alt: String, val url: String) : MdBlock()
    data object Divider : MdBlock()
}

private val ORDERED_RE = Regex("""^(\d+)[.)]\s+(.*)$""")
private val TASK_RE = Regex("""^[-*+]\s+\[([ xX])\]\s+(.*)$""")
private val HEADING_RE = Regex("""^(#{1,6})\s+(.*)$""")
private val IMAGE_LINE_RE = Regex("""^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)$""")
private val DIVIDER_RE = Regex("""^([-*_])\1{2,}$""")
private val TABLE_SEP_RE = Regex("""^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$""")
private val INLINE_RE = Regex("""(`[^`]+`|\*\*[^*]+\*\*|__[^_]+__|\*[^*\n]+\*|\[[^\]]+\]\([^)]+\))""")

private fun splitPipeRow(line: String): List<String> {
    val clean = line.trim().removePrefix("|").removeSuffix("|")
    return clean.split("|").map { it.trim() }
}

fun parseMarkdownBlocks(raw: String): List<MdBlock> {
    val lines = raw.replace("\r\n", "\n").lines()
    val out = mutableListOf<MdBlock>()
    var i = 0
    while (i < lines.size) {
        val line = lines[i]
        val trimmed = line.trim()
        if (trimmed.isEmpty()) {
            i++
            continue
        }
        // 围栏代码块
        if (trimmed.startsWith("```")) {
            val lang = trimmed.removePrefix("```").trim().take(24)
            val codeBuf = StringBuilder()
            i++
            while (i < lines.size && !lines[i].trim().startsWith("```")) {
                if (codeBuf.isNotEmpty()) codeBuf.append('\n')
                codeBuf.append(lines[i])
                i++
            }
            if (i < lines.size) i++
            out.add(MdBlock.CodeBlock(language = lang, code = codeBuf.toString()))
            continue
        }
        if (DIVIDER_RE.matches(trimmed)) {
            out.add(MdBlock.Divider)
            i++
            continue
        }
        // GFM 管道表格：表头行 + 分隔行(|---|---|) + 数据行
        if (trimmed.contains("|") && i + 1 < lines.size && TABLE_SEP_RE.matches(lines[i + 1].trim())) {
            val headers = splitPipeRow(trimmed)
            i += 2
            val rows = mutableListOf<List<String>>()
            while (i < lines.size) {
                val rTrim = lines[i].trim()
                if (rTrim.isEmpty() || !rTrim.contains("|")) break
                rows.add(splitPipeRow(rTrim))
                i++
            }
            if (headers.isNotEmpty()) {
                out.add(MdBlock.Table(headers = headers, rows = rows))
                continue
            }
        }
        val imageMatch = IMAGE_LINE_RE.matchEntire(trimmed)
        if (imageMatch != null) {
            out.add(MdBlock.Image(alt = imageMatch.groupValues[1].trim(), url = imageMatch.groupValues[2].trim()))
            i++
            continue
        }
        val heading = HEADING_RE.matchEntire(trimmed)
        if (heading != null) {
            out.add(MdBlock.Heading(heading.groupValues[1].length, heading.groupValues[2].trim()))
            i++
            continue
        }
        val task = TASK_RE.matchEntire(trimmed)
        if (task != null) {
            out.add(MdBlock.TaskItem(task.groupValues[1].equals("x", ignoreCase = true), task.groupValues[2]))
            i++
            continue
        }
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ") || trimmed.startsWith("+ ")) {
            out.add(MdBlock.BulletItem(trimmed.drop(2).trim()))
            i++
            continue
        }
        val ordered = ORDERED_RE.matchEntire(trimmed)
        if (ordered != null) {
            out.add(MdBlock.OrderedItem(ordered.groupValues[1], ordered.groupValues[2]))
            i++
            continue
        }
        if (trimmed.startsWith(">")) {
            val quoteLines = mutableListOf<String>()
            while (i < lines.size && lines[i].trim().startsWith(">")) {
                quoteLines.add(lines[i].trim().removePrefix(">").trim())
                i++
            }
            out.add(MdBlock.Quote(quoteLines.joinToString("\n")))
            continue
        }
        // 合并连续普通段落行
        val para = mutableListOf(trimmed)
        i++
        while (i < lines.size) {
            val nxt = lines[i].trim()
            val isNextTable = nxt.contains("|") && i + 1 < lines.size && TABLE_SEP_RE.matches(lines[i + 1].trim())
            if (nxt.isEmpty() || nxt.startsWith("```") || nxt.startsWith("#") ||
                nxt.startsWith(">") || nxt.startsWith("- ") || nxt.startsWith("* ") ||
                nxt.startsWith("+ ") || ORDERED_RE.matches(nxt) || DIVIDER_RE.matches(nxt) ||
                IMAGE_LINE_RE.matches(nxt) || isNextTable
            ) {
                break
            }
            para.add(nxt)
            i++
        }
        out.add(MdBlock.Paragraph(para.joinToString("\n")))
    }
    return out
}

private fun parseInlineMarkdown(
    text: String,
    primaryColor: Color,
    linkColor: Color,
    codeBg: Color,
): AnnotatedString = buildAnnotatedString {
    var cursor = 0
    for (m in INLINE_RE.findAll(text)) {
        if (m.range.first > cursor) {
            append(text.substring(cursor, m.range.first))
        }
        val token = m.value
        when {
            token.startsWith("`") && token.endsWith("`") && token.length > 2 -> {
                withStyle(
                    SpanStyle(
                        fontFamily = FontFamily.Monospace,
                        fontSize = 13.sp,
                        background = codeBg,
                        color = primaryColor,
                    )
                ) {
                    append(" ${token.substring(1, token.length - 1)} ")
                }
            }
            (token.startsWith("**") && token.endsWith("**") && token.length > 4) ||
                (token.startsWith("__") && token.endsWith("__") && token.length > 4) -> {
                withStyle(SpanStyle(fontWeight = FontWeight.SemiBold, color = primaryColor)) {
                    append(token.substring(2, token.length - 2))
                }
            }
            token.startsWith("*") && token.endsWith("*") && token.length > 2 -> {
                withStyle(SpanStyle(fontStyle = FontStyle.Italic)) {
                    append(token.substring(1, token.length - 1))
                }
            }
            token.startsWith("[") && token.contains("](") && token.endsWith(")") -> {
                val mid = token.indexOf("](")
                val label = token.substring(1, mid)
                withStyle(
                    SpanStyle(
                        color = linkColor,
                        textDecoration = TextDecoration.Underline,
                    )
                ) {
                    append(label)
                }
            }
            else -> append(token)
        }
        cursor = m.range.last + 1
    }
    if (cursor < text.length) {
        append(text.substring(cursor))
    }
}

/**
 * 原生 Compose Markdown 渲染器：供笔记阅读器、开发日志阅读器与 AI 知识库回答共用。
 * 遵循克制排版规范：标题上方留白大于下方、引用块用柔和底色而非单侧色条、代码块支持一键复制。
 */
@Composable
fun MarkdownText(
    markdown: String,
    modifier: Modifier = Modifier,
    compact: Boolean = false,
    onCopyCode: ((String) -> Unit)? = null,
    imageLoader: (suspend (String) -> Bitmap?)? = null,
) {
    val blocks = remember(markdown) { parseMarkdownBlocks(markdown) }
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(if (compact) 7.dp else 10.dp),
    ) {
        blocks.forEachIndexed { idx, block ->
            MarkdownBlockView(
                block = block,
                isFirst = idx == 0,
                compact = compact,
                onCopyCode = onCopyCode,
                imageLoader = imageLoader,
            )
        }
    }
}

/** 单块 Markdown 渲染单元：供 LazyColumn 按需懒渲染长篇笔记与开发日志。 */
@Composable
fun MarkdownBlockView(
    block: MdBlock,
    isFirst: Boolean = false,
    compact: Boolean = false,
    onCopyCode: ((String) -> Unit)? = null,
    imageLoader: (suspend (String) -> Bitmap?)? = null,
) {
    val sem = LocalDaymarkSemantics.current
    val context = LocalContext.current
    val bodyLineHeight = if (compact) 21.sp else 24.sp
    when (block) {
        is MdBlock.Heading -> {
            val topPad = if (isFirst) 0.dp else if (compact) 6.dp else 12.dp
            val style = when (block.level) {
                1 -> MaterialTheme.typography.titleLarge
                2 -> MaterialTheme.typography.titleMedium
                else -> MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.SemiBold)
            }
            Text(
                text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                style = style,
                color = sem.inkPrimary,
                modifier = Modifier.padding(top = topPad),
            )
        }

                is MdBlock.Paragraph -> {
                    Text(
                        text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                        style = MaterialTheme.typography.bodyMedium.copy(lineHeight = bodyLineHeight),
                        color = sem.inkPrimary.copy(alpha = 0.88f),
                    )
                }

                is MdBlock.BulletItem -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 4.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Text(
                            text = "•",
                            style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.Bold),
                            color = sem.inkTertiary,
                            modifier = Modifier.padding(end = 9.dp, top = 0.5.dp),
                        )
                        Text(
                            text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                            style = MaterialTheme.typography.bodyMedium.copy(lineHeight = bodyLineHeight),
                            color = sem.inkPrimary.copy(alpha = 0.90f),
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                is MdBlock.OrderedItem -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 2.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Text(
                            text = "${block.index}.",
                            style = MaterialTheme.typography.bodyMedium.copy(
                                fontWeight = FontWeight.Medium,
                                fontFeatureSettings = "tnum",
                            ),
                            color = sem.inkSecondary,
                            modifier = Modifier.padding(end = 8.dp),
                        )
                        Text(
                            text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                            style = MaterialTheme.typography.bodyMedium.copy(lineHeight = bodyLineHeight),
                            color = sem.inkPrimary.copy(alpha = 0.90f),
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                is MdBlock.TaskItem -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 2.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Icon(
                            imageVector = if (block.checked) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank,
                            contentDescription = null,
                            tint = if (block.checked) sem.onlineGreen else sem.inkTertiary,
                            modifier = Modifier
                                .padding(top = 2.dp, end = 8.dp)
                                .size(17.dp),
                        )
                        Text(
                            text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                            style = MaterialTheme.typography.bodyMedium.copy(
                                lineHeight = bodyLineHeight,
                                textDecoration = if (block.checked) TextDecoration.LineThrough else TextDecoration.None,
                            ),
                            color = if (block.checked) sem.inkTertiary else sem.inkPrimary.copy(alpha = 0.90f),
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                is MdBlock.Quote -> {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp),
                        color = sem.iconWell.copy(alpha = 0.72f),
                    ) {
                        Text(
                            text = parseInlineMarkdown(block.text, sem.inkPrimary, sem.linkBlue, sem.cardSurface),
                            style = MaterialTheme.typography.bodyMedium.copy(
                                lineHeight = bodyLineHeight,
                                fontStyle = FontStyle.Italic,
                            ),
                            color = sem.inkSecondary,
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp),
                        )
                    }
                }

                is MdBlock.CodeBlock -> {
                    Surface(
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(12.dp),
                        color = MaterialTheme.colorScheme.background,
                    ) {
                        Column(modifier = Modifier.fillMaxWidth()) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(start = 12.dp, end = 8.dp, top = 7.dp, bottom = 5.dp),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.SpaceBetween,
                            ) {
                                Text(
                                    text = block.language.ifBlank { "CODE" }.uppercase(),
                                    style = MaterialTheme.typography.labelSmall.copy(
                                        fontFamily = FontFamily.Monospace,
                                        letterSpacing = 0.5.sp,
                                    ),
                                    color = sem.inkTertiary,
                                )
                                Row(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(8.dp))
                                        .clickable {
                                            if (onCopyCode != null) {
                                                onCopyCode(block.code)
                                            } else {
                                                val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                                                cm.setPrimaryClip(ClipData.newPlainText("code", block.code))
                                            }
                                        }
                                        .padding(horizontal = 8.dp, vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Icon(
                                        imageVector = Icons.Outlined.ContentCopy,
                                        contentDescription = "复制代码",
                                        tint = sem.inkSecondary,
                                        modifier = Modifier.size(13.dp),
                                    )
                                    Spacer(modifier = Modifier.width(4.dp))
                                    Text(
                                        text = "复制",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = sem.inkSecondary,
                                    )
                                }
                            }
                            HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .horizontalScroll(rememberScrollState())
                                    .padding(horizontal = 12.dp, vertical = 10.dp),
                            ) {
                                Text(
                                    text = block.code,
                                    style = MaterialTheme.typography.bodySmall.copy(
                                        fontFamily = FontFamily.Monospace,
                                        lineHeight = 19.sp,
                                    ),
                                    color = sem.inkPrimary,
                                )
                            }
                        }
                    }
                }

        is MdBlock.Table -> {
            val colCount = block.headers.size.coerceAtLeast(1)
            val colWeights = remember(block.headers, block.rows) {
                (0 until colCount).map { c ->
                    val maxLen = maxOf(
                        block.headers.getOrNull(c)?.length ?: 0,
                        block.rows.maxOfOrNull { it.getOrNull(c)?.length ?: 0 } ?: 0,
                    )
                    (maxLen.coerceIn(4, 24) / 6f).coerceIn(1f, 2.8f)
                }
            }
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = MaterialTheme.colorScheme.background,
            ) {
                if (colCount <= 3) {
                    Column(modifier = Modifier.fillMaxWidth()) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(sem.iconWell.copy(alpha = 0.72f))
                                .padding(vertical = 9.dp, horizontal = 6.dp),
                        ) {
                            block.headers.forEachIndexed { c, head ->
                                Text(
                                    text = parseInlineMarkdown(head, sem.inkPrimary, sem.linkBlue, sem.cardSurface),
                                    style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = sem.inkPrimary,
                                    modifier = Modifier
                                        .weight(colWeights[c])
                                        .padding(horizontal = 8.dp),
                                )
                            }
                        }
                        block.rows.forEach { rowCells ->
                            HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = 8.dp, horizontal = 6.dp),
                            ) {
                                for (c in 0 until colCount) {
                                    val cell = rowCells.getOrNull(c).orEmpty()
                                    Text(
                                        text = parseInlineMarkdown(cell, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                                        style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                                        color = sem.inkSecondary,
                                        modifier = Modifier
                                            .weight(colWeights[c])
                                            .padding(horizontal = 8.dp),
                                    )
                                }
                            }
                        }
                    }
                } else {
                    val colWidths = colWeights.map { w -> (w * 72f).dp.coerceIn(96.dp, 200.dp) }
                    val totalWidth = colWidths.fold(12.dp) { acc, w -> acc + w }
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .horizontalScroll(rememberScrollState()),
                    ) {
                        Column(modifier = Modifier.width(totalWidth)) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(sem.iconWell.copy(alpha = 0.72f))
                                    .padding(vertical = 9.dp, horizontal = 6.dp),
                            ) {
                                block.headers.forEachIndexed { c, head ->
                                    Text(
                                        text = parseInlineMarkdown(head, sem.inkPrimary, sem.linkBlue, sem.cardSurface),
                                        style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.SemiBold),
                                        color = sem.inkPrimary,
                                        modifier = Modifier
                                            .width(colWidths[c])
                                            .padding(horizontal = 8.dp),
                                    )
                                }
                            }
                            block.rows.forEach { rowCells ->
                                HorizontalDivider(thickness = 0.5.dp, color = sem.divider)
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .padding(vertical = 8.dp, horizontal = 6.dp),
                                ) {
                                    for (c in 0 until colCount) {
                                        val cell = rowCells.getOrNull(c).orEmpty()
                                        Text(
                                            text = parseInlineMarkdown(cell, sem.inkPrimary, sem.linkBlue, sem.iconWell),
                                            style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                                            color = sem.inkSecondary,
                                            modifier = Modifier
                                                .width(colWidths[c])
                                                .padding(horizontal = 8.dp),
                                        )
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        is MdBlock.Image -> {
            MarkdownInlineImage(
                alt = block.alt,
                url = block.url,
                imageLoader = imageLoader,
            )
        }

        MdBlock.Divider -> {
            HorizontalDivider(
                modifier = Modifier.padding(vertical = 4.dp),
                thickness = 0.5.dp,
                color = sem.divider,
            )
        }
    }
}

@Composable
private fun MarkdownInlineImage(
    alt: String,
    url: String,
    imageLoader: (suspend (String) -> Bitmap?)?,
) {
    val sem = LocalDaymarkSemantics.current
    var bitmap by remember(url) { mutableStateOf<Bitmap?>(null) }
    var loading by remember(url) { mutableStateOf(imageLoader != null) }
    var failed by remember(url) { mutableStateOf(imageLoader == null) }
    var showLightbox by remember { mutableStateOf(false) }

    LaunchedEffect(url, imageLoader) {
        if (imageLoader == null) {
            loading = false
            failed = true
            return@LaunchedEffect
        }
        loading = true
        failed = false
        val loaded = runCatching { imageLoader(url) }.getOrNull()
        bitmap = loaded
        loading = false
        failed = loaded == null
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 2.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .clickable(enabled = bitmap != null) { showLightbox = true },
            shape = RoundedCornerShape(12.dp),
            color = sem.iconWell,
        ) {
            when {
                bitmap != null -> {
                    Image(
                        bitmap = bitmap!!.asImageBitmap(),
                        contentDescription = alt.ifBlank { "笔记图片" },
                        contentScale = ContentScale.FillWidth,
                        modifier = Modifier
                            .fillMaxWidth()
                            .heightIn(max = 320.dp),
                    )
                }
                loading -> {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(140.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        CircularProgressIndicator(
                            modifier = Modifier.size(22.dp),
                            strokeWidth = 2.dp,
                            color = sem.inkSecondary,
                        )
                    }
                }
                else -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 14.dp, vertical = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Icon(
                            imageVector = Icons.Outlined.BrokenImage,
                            contentDescription = null,
                            tint = sem.inkTertiary,
                            modifier = Modifier.size(18.dp),
                        )
                        Text(
                            text = alt.ifBlank { "图片暂无法加载（请确认电脑在线）" },
                            style = MaterialTheme.typography.bodySmall,
                            color = sem.inkTertiary,
                        )
                    }
                }
            }
        }
        if (alt.isNotBlank() && bitmap != null) {
            Text(
                text = alt,
                style = MaterialTheme.typography.labelSmall,
                color = sem.inkTertiary,
                modifier = Modifier.padding(horizontal = 4.dp),
            )
        }
    }

    if (showLightbox && bitmap != null) {
        Dialog(
            onDismissRequest = { showLightbox = false },
            properties = DialogProperties(usePlatformDefaultWidth = false),
        ) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Color.Black.copy(alpha = 0.92f))
                    .clickable { showLightbox = false },
            ) {
                Image(
                    bitmap = bitmap!!.asImageBitmap(),
                    contentDescription = alt.ifBlank { "预览大图" },
                    contentScale = ContentScale.Fit,
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(16.dp),
                )
                IconButton(
                    onClick = { showLightbox = false },
                    modifier = Modifier
                        .align(Alignment.TopEnd)
                        .padding(top = 36.dp, end = 16.dp),
                ) {
                    Icon(
                        imageVector = Icons.Rounded.Close,
                        contentDescription = "关闭",
                        tint = Color.White,
                    )
                }
            }
        }
    }
}
