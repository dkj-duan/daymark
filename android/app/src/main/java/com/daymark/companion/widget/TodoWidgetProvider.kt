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
import com.daymark.companion.domain.model.TodoFilter
import com.daymark.companion.domain.model.TodoItem
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * 桌面「今日待办」交互小组件：
 * - 展示最多 5 条未完成今日待办，点击任意一条直接打卡并与电脑端同步；
 * - 支持一键刷新与点击标题跳转至 App 待办页；
 * - 断网时优雅展示本地 Room 缓存，绝不阻塞主线程。
 */
class TodoWidgetProvider : AppWidgetProvider() {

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
        when (intent.action) {
            ACTION_REFRESH -> {
                val pending = goAsync()
                scope.launch {
                    try {
                        val mgr = AppWidgetManager.getInstance(context)
                        val ids = mgr.getAppWidgetIds(ComponentName(context, TodoWidgetProvider::class.java))
                        if (ids.isNotEmpty()) refreshAllWidgets(context, mgr, ids)
                    } finally {
                        pending.finish()
                    }
                }
            }
            ACTION_TOGGLE_TODO -> {
                val todoId = intent.getLongExtra(EXTRA_TODO_ID, -1L)
                if (todoId <= 0L) return
                val pending = goAsync()
                scope.launch {
                    try {
                        val app = context.applicationContext as? DaymarkApp
                        app?.container?.repository?.toggleTodo(todoId)
                        val mgr = AppWidgetManager.getInstance(context)
                        val ids = mgr.getAppWidgetIds(ComponentName(context, TodoWidgetProvider::class.java))
                        if (ids.isNotEmpty()) refreshAllWidgets(context, mgr, ids)
                    } finally {
                        pending.finish()
                    }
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
        val (page, live) = if (activePc != null) {
            repo.fetchTodos(TodoFilter.TODAY, limit = 8, offset = 0)
        } else {
            return updateViews(context, mgr, ids, emptyList(), paired = false, live = false)
        }
        val openItems = page.items.filterNot { it.done }
        updateViews(context, mgr, ids, openItems, paired = true, live = live)
    }

    private fun updateViews(
        context: Context,
        mgr: AppWidgetManager,
        ids: IntArray,
        todos: List<TodoItem>,
        paired: Boolean,
        live: Boolean,
    ) {
        val rowIds = listOf(
            R.id.widget_row_1 to R.id.widget_text_1,
            R.id.widget_row_2 to R.id.widget_text_2,
            R.id.widget_row_3 to R.id.widget_text_3,
            R.id.widget_row_4 to R.id.widget_text_4,
            R.id.widget_row_5 to R.id.widget_text_5,
        )

        ids.forEach { widgetId ->
            val views = RemoteViews(context.packageName, R.layout.widget_today_todo)
            views.setTextViewText(R.id.widget_count, todos.size.toString())

            // 点击标题栏进入 App「待办」Tab
            val openAppIntent = Intent(context, MainActivity::class.java).apply {
                putExtra(MainActivity.EXTRA_OPEN_DEST, MainActivity.DEST_TODO)
                addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            }
            val openPi = PendingIntent.getActivity(
                context,
                widgetId * 10 + 1,
                openAppIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            views.setOnClickPendingIntent(R.id.widget_header, openPi)

            // 点击刷新按钮拉取最新今日待办
            val refreshIntent = Intent(context, TodoWidgetProvider::class.java).apply {
                action = ACTION_REFRESH
            }
            val refreshPi = PendingIntent.getBroadcast(
                context,
                widgetId * 10 + 2,
                refreshIntent,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            views.setOnClickPendingIntent(R.id.widget_refresh, refreshPi)

            if (!paired) {
                views.setViewVisibility(R.id.widget_empty, View.VISIBLE)
                views.setViewVisibility(R.id.widget_list, View.GONE)
                views.setTextViewText(R.id.widget_empty, "点击配对电脑后同步待办")
                views.setOnClickPendingIntent(R.id.widget_empty, openPi)
                views.setTextViewText(R.id.widget_footer, "日迹伴侣 · 未配对")
            } else if (todos.isEmpty()) {
                views.setViewVisibility(R.id.widget_empty, View.VISIBLE)
                views.setViewVisibility(R.id.widget_list, View.GONE)
                views.setTextViewText(R.id.widget_empty, "今日待办已全部完成")
                views.setOnClickPendingIntent(R.id.widget_empty, openPi)
                views.setTextViewText(
                    R.id.widget_footer,
                    if (live) "已与电脑同步 · 日迹伴侣" else "离线缓存 · 点击右上角重试",
                )
            } else {
                views.setViewVisibility(R.id.widget_empty, View.GONE)
                views.setViewVisibility(R.id.widget_list, View.VISIBLE)
                rowIds.forEachIndexed { idx, (rowId, textId) ->
                    val todo = todos.getOrNull(idx)
                    if (todo != null) {
                        views.setViewVisibility(rowId, View.VISIBLE)
                        val prefix = if (todo.priority >= 2) "「高」" else ""
                        views.setTextViewText(textId, "$prefix${todo.title}")
                        val toggleIntent = Intent(context, TodoWidgetProvider::class.java).apply {
                            action = ACTION_TOGGLE_TODO
                            putExtra(EXTRA_TODO_ID, todo.id)
                        }
                        val togglePi = PendingIntent.getBroadcast(
                            context,
                            (widgetId * 100 + idx + 10),
                            toggleIntent,
                            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                        )
                        views.setOnClickPendingIntent(rowId, togglePi)
                    } else {
                        views.setViewVisibility(rowId, View.GONE)
                    }
                }
                val suffix = if (todos.size > rowIds.size) "（另有 ${todos.size - rowIds.size} 条）" else ""
                views.setTextViewText(
                    R.id.widget_footer,
                    if (live) "点击待办直接打卡$suffix" else "离线缓存$suffix",
                )
            }

            mgr.updateAppWidget(widgetId, views)
        }
    }

    companion object {
        const val ACTION_REFRESH = "com.daymark.companion.widget.ACTION_REFRESH"
        const val ACTION_TOGGLE_TODO = "com.daymark.companion.widget.ACTION_TOGGLE_TODO"
        private const val EXTRA_TODO_ID = "todo_id"

        private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

        /** App 内新增或打卡待办后调用，静默同步桌面小组件。 */
        fun requestRefresh(context: Context) {
            runCatching {
                val mgr = AppWidgetManager.getInstance(context)
                val ids = mgr.getAppWidgetIds(ComponentName(context, TodoWidgetProvider::class.java))
                if (ids.isNotEmpty()) {
                    val intent = Intent(context, TodoWidgetProvider::class.java).apply {
                        action = ACTION_REFRESH
                    }
                    context.sendBroadcast(intent)
                }
            }
        }
    }
}
