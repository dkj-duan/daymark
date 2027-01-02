package com.daymark.companion

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.CheckBox
import androidx.compose.material.icons.rounded.ContentPasteGo
import androidx.compose.material.icons.rounded.EditNote
import androidx.compose.material.icons.rounded.Image
import androidx.compose.material.icons.rounded.Inbox
import androidx.compose.material.icons.rounded.OpenInBrowser
import androidx.compose.material.icons.rounded.PictureAsPdf
import androidx.compose.material.icons.rounded.UploadFile
import androidx.compose.material.icons.rounded.VideoLibrary
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.daymark.companion.domain.model.AppResult
import com.daymark.companion.ui.theme.DaymarkTheme
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import kotlinx.coroutines.launch

/**
 * 系统级「分享 → 发到日迹电脑」透明底部卡片入口：
 * 在微信、相册、浏览器、小红书等任意 App 点击系统分享即可 1 秒直达电脑。
 */
class ShareReceiverActivity : ComponentActivity() {
    @OptIn(ExperimentalMaterial3Api::class)
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        val sharedText = intent?.getStringExtra(Intent.EXTRA_TEXT)?.trim().orEmpty()
        val sharedSubject = intent?.getStringExtra(Intent.EXTRA_SUBJECT)?.trim().orEmpty()
        val sharedUris = extractSharedUris(intent)
        val app = application as DaymarkApp

        if (sharedText.isBlank() && sharedUris.isEmpty()) {
            Toast.makeText(this, "未识别到可发送的内容", Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        if (app.container.deviceStore.activePc() == null) {
            Toast.makeText(this, "请先打开日迹伴侣配对一台电脑", Toast.LENGTH_LONG).show()
            startActivity(Intent(this, MainActivity::class.java))
            finish()
            return
        }

        setContent {
            val themeMode by app.container.deviceStore.themeMode.collectAsState()
            val dynamicColor by app.container.deviceStore.useDynamicColor.collectAsState()
            val scope = rememberCoroutineScope()
            var busy by remember { mutableStateOf(false) }

            DaymarkTheme(themeMode = themeMode, useDynamicColor = dynamicColor) {
                val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
                ModalBottomSheet(
                    onDismissRequest = { if (!busy) finish() },
                    sheetState = sheetState,
                    containerColor = MaterialTheme.colorScheme.surface,
                ) {
                    ShareSheetContent(
                        pcName = app.container.deviceStore.activePc()?.pcName ?: "日迹电脑",
                        sharedText = sharedText,
                        sharedUris = sharedUris,
                        busy = busy,
                        onSendFiles = { nextAction, label ->
                            app.container.transfers.enqueueUploads(sharedUris, nextAction = nextAction, source = "share")
                            Toast.makeText(this@ShareReceiverActivity, "已发往$label（${sharedUris.size} 项）", Toast.LENGTH_SHORT).show()
                            finish()
                        },
                        onSendAction = { action ->
                            scope.launch {
                                busy = true
                                val repo = app.container.repository
                                val res = when (action) {
                                    "clipboard" -> repo.pushClipboard(sharedText)
                                    "open_url" -> repo.openUrl(extractUrl(sharedText) ?: sharedText)
                                    "inbox" -> repo.createInbox(sharedSubject.ifBlank { sharedText.take(60) }, sharedText)
                                    "todo" -> repo.createTodo(sharedSubject.ifBlank { sharedText.take(180) }, notes = sharedText)
                                    "daily" -> repo.createDaily(sharedText, title = sharedSubject)
                                    else -> AppResult.Failure("UNKNOWN", "未知目标")
                                }
                                val msg = when (res) {
                                    is AppResult.Success -> res.data
                                    is AppResult.Failure -> res.message
                                }
                                Toast.makeText(this@ShareReceiverActivity, msg, Toast.LENGTH_SHORT).show()
                                finish()
                            }
                        },
                    )
                }
            }
        }
    }

    private fun extractSharedUris(intent: Intent?): List<Uri> {
        if (intent == null) return emptyList()
        val out = ArrayList<Uri>()
        when (intent.action) {
            Intent.ACTION_SEND -> {
                val u = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(Intent.EXTRA_STREAM)
                }
                if (u != null) out.add(u)
            }
            Intent.ACTION_SEND_MULTIPLE -> {
                val list = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM)
                }
                if (list != null) out.addAll(list)
            }
        }
        return out
    }
}

@Composable
private fun ShareSheetContent(
    pcName: String,
    sharedText: String,
    sharedUris: List<Uri>,
    busy: Boolean,
    onSendFiles: (nextAction: String, label: String) -> Unit,
    onSendAction: (String) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val foundUrl = remember(sharedText) { extractUrl(sharedText) }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .navigationBarsPadding()
            .padding(horizontal = 20.dp, vertical = 6.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Text("发往 $pcName", style = MaterialTheme.typography.titleLarge)

        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(14.dp),
            color = MaterialTheme.colorScheme.background,
            border = BorderStroke(0.5.dp, sem.divider),
        ) {
            Text(
                text = when {
                    sharedUris.isNotEmpty() -> "已选 ${sharedUris.size} 个文件 / 图片"
                    else -> sharedText
                },
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 3,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(12.dp),
            )
        }

        if (busy) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = 20.dp),
                horizontalArrangement = Arrangement.Center,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                CircularProgressIndicator(modifier = Modifier.size(22.dp), strokeWidth = 2.5.dp)
                Spacer(modifier = Modifier.width(10.dp))
                Text("正在发送到电脑…", style = MaterialTheme.typography.bodyMedium)
            }
        } else {
            if (sharedUris.isNotEmpty()) {
                ShareTargetRow(
                    icon = Icons.Rounded.UploadFile,
                    title = "发送到电脑收件目录",
                    subtitle = "原文件直传，电脑端自动入收件箱并弹出提醒",
                    onClick = { onSendFiles("inbox", "电脑收件箱") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.Image,
                    title = "直通电脑图片工作台",
                    subtitle = "收到后提示直达压缩、调色与批量处理",
                    onClick = { onSendFiles("image_work", "图片工作台") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.PictureAsPdf,
                    title = "直通电脑 PDF 工具",
                    subtitle = "收到后提示直达合并、拆分或提取",
                    onClick = { onSendFiles("pdf_work", "PDF 工具") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.VideoLibrary,
                    title = "直通电脑音视频工作台",
                    subtitle = "收到后提示直达剪辑、转码或提音频",
                    onClick = { onSendFiles("media_work", "音视频工作台") },
                )
            }
            if (sharedText.isNotBlank()) {
                if (foundUrl != null) {
                    ShareTargetRow(
                        icon = Icons.Rounded.OpenInBrowser,
                        title = "在电脑浏览器打开链接",
                        subtitle = foundUrl,
                        onClick = { onSendAction("open_url") },
                    )
                }
                ShareTargetRow(
                    icon = Icons.Rounded.ContentPasteGo,
                    title = "复制到电脑剪贴板",
                    subtitle = "在电脑端直接 Ctrl+V 即可粘贴",
                    onClick = { onSendAction("clipboard") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.Inbox,
                    title = "存入统一收件箱",
                    subtitle = "稍后在电脑端整理、转待办或存笔记",
                    onClick = { onSendAction("inbox") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.CheckBox,
                    title = "新建今日待办",
                    subtitle = "断网时自动暂存，连网补同步",
                    onClick = { onSendAction("todo") },
                )
                ShareTargetRow(
                    icon = Icons.Rounded.EditNote,
                    title = "记入今日日报",
                    subtitle = "追加到电脑端今日工作条目",
                    onClick = { onSendAction("daily") },
                )
            }
        }
        Spacer(modifier = Modifier.height(10.dp))
    }
}

@Composable
private fun ShareTargetRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        color = MaterialTheme.colorScheme.background,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(36.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(MaterialTheme.colorScheme.surface),
                contentAlignment = Alignment.Center,
            ) {
                Icon(icon, contentDescription = null, tint = LocalDaymarkSemantics.current.inkPrimary, modifier = Modifier.size(19.dp))
            }
            Spacer(modifier = Modifier.width(12.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(title, style = MaterialTheme.typography.titleSmall)
                Text(
                    subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
            }
        }
    }
}

private val URL_REGEX = Regex("""https?://[^\s<>"]+""")

private fun extractUrl(text: String): String? = URL_REGEX.find(text)?.value
