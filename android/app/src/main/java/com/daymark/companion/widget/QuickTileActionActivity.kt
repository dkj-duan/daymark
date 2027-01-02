package com.daymark.companion.widget

import android.content.ClipboardManager
import android.content.Context
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.lifecycle.lifecycleScope
import com.daymark.companion.DaymarkApp
import com.daymark.companion.domain.model.AppResult
import kotlinx.coroutines.launch

/**
 * 透明无界面的极速桥接 Activity：
 * Android 10+ 限制后台 Service 读取系统剪贴板，通过短暂获取窗口焦点读取当前剪贴板并推送到电脑，
 * 完成后立即退出且不进入最近任务列表。
 */
class QuickTileActionActivity : ComponentActivity() {
    private var handled = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || handled) return
        handled = true
        when (intent?.action) {
            ACTION_SEND_CLIPBOARD -> sendClipboardAndFinish()
            else -> finish()
        }
    }

    private fun sendClipboardAndFinish() {
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val text = cm.primaryClip?.takeIf { it.itemCount > 0 }
            ?.getItemAt(0)
            ?.coerceToText(this)
            ?.toString()
            ?.trim()
            .orEmpty()

        if (text.isBlank()) {
            Toast.makeText(this, "手机剪贴板为空，暂无文字可发送", Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        val app = application as? DaymarkApp
        if (app == null || app.container.deviceStore.activePc() == null) {
            Toast.makeText(this, "请先打开日迹伴侣配对电脑", Toast.LENGTH_SHORT).show()
            finish()
            return
        }

        lifecycleScope.launch {
            val msg = when (val r = app.container.repository.pushClipboard(text, queueIfOffline = true)) {
                is AppResult.Success -> r.data
                is AppResult.Failure -> r.message
            }
            Toast.makeText(this@QuickTileActionActivity, msg, Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    companion object {
        const val ACTION_SEND_CLIPBOARD = "com.daymark.companion.ACTION_SEND_CLIPBOARD"
    }
}
