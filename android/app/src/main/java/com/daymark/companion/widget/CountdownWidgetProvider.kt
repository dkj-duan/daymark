package com.daymark.companion.widget

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.view.View
import android.widget.RemoteViews
import com.daymark.companion.DaymarkApp
import com.daymark.companion.MainActivity
import com.daymark.companion.R
import com.daymark.companion.domain.model.CountdownItem
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * 桌面「倒数日与纪念日」小组件（M11）：
 * - 展示最近 4 条倒数日/纪念日及等宽剩余天数胶囊；
 * - 断网时自动读取本地缓存，收到电脑端 SSE 变更时自动刷新。
 */
class CountdownWidgetProvider : AppWidgetProvider() {

    override fun onUpdate(
        context: Context,
        appWidgetManager: AppWidgetManager,
        appWidgetIds: IntArray,
    ) {
        val pending = goAsync()
        scope.launch {
            try {
                refreshAllWidgets(context, appWidgetManager, appWidgetIds)
            } finally {
                pending.finish()
            }
        }
    }

    override fun onReceive(context: Context, intent: Intent) {
        super.onReceive(context, intent)
        if (intent.action == ACTION_REFRESH) {
            val pending = goAsync()
            scope.launch {
                try {
                    val mgr = AppWidgetManager.getInstance(context)
                    val ids = mgr.getAppWidgetIds(ComponentName(context, CountdownWidgetProvider::class.java))
                    if (ids.isNotEmpty()) refreshAllWidgets(context, mgr, ids)
                } finally {
                    pending.finish()
                }
            }
        }
    }

    private suspend fun refreshAllWidgets(
        context: Context,
        mgr: AppWidgetManager,
        ids: IntArray,
    ) {
        val app = context.applicationContext as? DaymarkApp ?: return
        val repo = app.container.repository
        val activePc = repo.store.activePc()
        if (activePc == null) {
            updateViews(context, mgr, ids, emptyList(), paired = false)
            return
        }
        val (items, _) = repo.fetchCountdowns(limit = 8)
        updateViews(context, mgr, ids, items, paired = true)
    }

    private fun formatDaysBadge(item: CountdownItem): String {
        if (item.kind == "anniversary") {
            val since = item.daysSince
            if (since != null && since >= 0) return "已 ${since} 天"
        }
        val until = item.daysUntil
        if (until != null) {
            return when {
                until == 0 -> "就是今天"
                until > 0 -> "还有 ${until} 天"
                else -> "已过 ${-until} 天"
            }
        }
        val left = item.daysLeft
        return when {
            left == null -> item.day.take(10)
            left == 0 -> "就是今天"
            left > 0 -> "还有 ${left} 天"
            else -> "已过 ${-left} 天"
        }
    }

    private fun updateViews(
        context: Context,
        mgr: AppWidgetManager,
        ids: IntArray,
        items: List<CountdownItem>,
        paired: Boolean,
    ) {
        val rows = listOf(
            Triple(R.id.cd_row_1, R.id.cd_title_1, R.id.cd_badge_1),
            Triple(R.id.cd_row_2, R.id.cd_title_2, R.id.cd_badge_2),
            Triple(R.id.cd_row_3, R.id.cd_title_3, R.id.cd_badge_3),
            Triple(R.id.cd_row_4, R.id.cd_title_4, R.id.cd_badge_4),
        )

        ids.forEach { widgetId ->
            val views = RemoteViews(context.packageName, R.layout.widget_countdown)
            views.setTextViewText(R.id.cd_widget_count, items.size.toString())

            val openIntent = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            }
            val openPi = PendingIntent.getActivity(
                context,
                3100,
                openIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            views.setOnClickPendingIntent(R.id.cd_widget_header, openPi)

            val refreshIntent = Intent(context, CountdownWidgetProvider::class.java).apply {
                action = ACTION_REFRESH
            }
            val refreshPi = PendingIntent.getBroadcast(
                context,
                3101,
                refreshIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            views.setOnClickPendingIntent(R.id.cd_widget_refresh, refreshPi)

            if (!paired || items.isEmpty()) {
                views.setViewVisibility(R.id.cd_widget_list, View.GONE)
                views.setViewVisibility(R.id.cd_widget_empty, View.VISIBLE)
                views.setTextViewText(
                    R.id.cd_widget_empty,
                    if (!paired) "打开日迹伴侣扫码配对电脑" else "暂无倒数日，可在电脑端添加",
                )
            } else {
                views.setViewVisibility(R.id.cd_widget_empty, View.GONE)
                views.setViewVisibility(R.id.cd_widget_list, View.VISIBLE)
                rows.forEachIndexed { idx, (rowId, titleId, badgeId) ->
                    val cd = items.getOrNull(idx)
                    if (cd == null) {
                        views.setViewVisibility(rowId, View.GONE)
                    } else {
                        views.setViewVisibility(rowId, View.VISIBLE)
                        val sub = if (cd.lunarLabel.isNotBlank()) " · ${cd.lunarLabel}" else ""
                        views.setTextViewText(titleId, "${cd.title}$sub")
                        views.setTextViewText(badgeId, formatDaysBadge(cd))
                        views.setOnClickPendingIntent(rowId, openPi)
                    }
                }
            }
            mgr.updateAppWidget(widgetId, views)
        }
    }

    companion object {
        const val ACTION_REFRESH = "com.daymark.companion.widget.ACTION_REFRESH_COUNTDOWN"
        private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        fun requestRefresh(context: Context) {
            val mgr = AppWidgetManager.getInstance(context)
            val ids = mgr.getAppWidgetIds(ComponentName(context, CountdownWidgetProvider::class.java))
            if (ids.isEmpty()) return
            val intent = Intent(context, CountdownWidgetProvider::class.java).apply {
                action = ACTION_REFRESH
            }
            context.sendBroadcast(intent)
        }
    }
}
