package com.daymark.companion.ui.components

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.domain.model.WeekDayActivity
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.ui.theme.LocalReducedMotion
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private val WEEK_LABELS = listOf("一", "二", "三", "四", "五", "六", "日")
private val GIT_ORANGE = Color(0xFFEA580C)

/**
 * 首页「本周轨迹」原生堆叠柱状图：
 * - 蓝（随手记）· 橙（Git 提交）· 绿（已完成待办），与桌面端「本周轨迹」完全同源；
 * - 点击任意柱子高亮查看当日拆解，支持无障碍减动效与等宽数字。
 */
@Composable
fun WeeklyActivityBarChart(
    series: List<WeekDayActivity>,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val todayStr = remember { SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date()) }
    var selectedIdx by remember(series) { mutableIntStateOf(-1) }
    var appeared by remember { mutableStateOf(reduced) }
    LaunchedEffect(series) { appeared = true }

    val progress by animateFloatAsState(
        targetValue = if (appeared) 1f else 0f,
        animationSpec = tween(durationMillis = if (reduced) 0 else 420, easing = DaymarkMotion.EaseOut),
        label = "weekBarsAnim",
    )

    val maxTotal = remember(series) {
        (series.maxOfOrNull { it.total } ?: 0).coerceAtLeast(4)
    }
    val weekTotal = remember(series) { series.sumOf { it.total } }
    val todayIdx = remember(series, todayStr) { series.indexOfFirst { it.day == todayStr } }
    val activeDays = remember(series, todayIdx) {
        if (todayIdx >= 0) (todayIdx + 1) else series.size.coerceAtLeast(1)
    }
    val avg = remember(weekTotal, activeDays) {
        (weekTotal.toFloat() / activeDays.coerceAtLeast(1))
    }

    val selected = series.getOrNull(selectedIdx)

    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        // 顶部摘要 + 图例
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(
                text = if (selected != null) {
                    val label = WEEK_LABELS.getOrNull(selectedIdx)?.let { "周$it" } ?: selected.day.takeLast(5)
                    "$label · 共 ${selected.total} 项"
                } else {
                    String.format(Locale.US, "本周 %d 项 · 日均 %.1f", weekTotal, avg)
                },
                style = MaterialTheme.typography.labelMedium.copy(
                    fontWeight = FontWeight.SemiBold,
                    fontFeatureSettings = "tnum",
                ),
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Spacer(modifier = Modifier.width(8.dp))
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                ChartLegendDot("随手记", sem.linkBlue)
                ChartLegendDot("提交", GIT_ORANGE)
                ChartLegendDot("待办", sem.onlineGreen)
            }
        }

        // 7 天堆叠圆角柱状图
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(106.dp),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.Bottom,
        ) {
            series.take(7).forEachIndexed { idx, item ->
                val isToday = item.day == todayStr
                val isFuture = todayIdx in 0..6 && idx > todayIdx
                val isSelected = selectedIdx == idx
                val frac = if (item.total > 0) {
                    ((item.total.toFloat() / maxTotal) * progress).coerceIn(0.10f, 1f)
                } else {
                    0f
                }

                Column(
                    modifier = Modifier
                        .weight(1f)
                        .clip(RoundedCornerShape(10.dp))
                        .clickable(
                            enabled = !isFuture,
                            interactionSource = remember { MutableInteractionSource() },
                            indication = null,
                        ) {
                            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                            selectedIdx = if (selectedIdx == idx) -1 else idx
                        },
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    // 顶部数字
                    Text(
                        text = if (item.total > 0) "${item.total}" else "",
                        style = MaterialTheme.typography.labelSmall.copy(
                            fontSize = 10.sp,
                            fontWeight = if (isSelected || isToday) FontWeight.Bold else FontWeight.Medium,
                            fontFeatureSettings = "tnum",
                        ),
                        color = when {
                            isSelected -> sem.linkBlue
                            isToday -> sem.inkPrimary
                            else -> sem.inkTertiary
                        },
                        modifier = Modifier.height(14.dp),
                    )
                    Spacer(modifier = Modifier.height(3.dp))
                    // 柱槽 + 堆叠段
                    Box(
                        modifier = Modifier
                            .width(24.dp)
                            .weight(1f)
                            .clip(RoundedCornerShape(topStart = 7.dp, topEnd = 7.dp, bottomStart = 3.dp, bottomEnd = 3.dp))
                            .background(
                                when {
                                    isSelected -> sem.linkBlueSoft
                                    isFuture -> sem.iconWell.copy(alpha = 0.45f)
                                    else -> sem.iconWell
                                },
                            ),
                        contentAlignment = Alignment.BottomCenter,
                    ) {
                        if (item.total > 0) {
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height((66f * frac).dp)
                                    .clip(RoundedCornerShape(topStart = 7.dp, topEnd = 7.dp, bottomStart = 3.dp, bottomEnd = 3.dp)),
                            ) {
                                if (item.todosDone > 0) {
                                    Box(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .weight(item.todosDone.toFloat())
                                            .background(sem.onlineGreen),
                                    )
                                }
                                if (item.git > 0) {
                                    Box(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .weight(item.git.toFloat())
                                            .background(GIT_ORANGE),
                                    )
                                }
                                if (item.manual > 0) {
                                    Box(
                                        modifier = Modifier
                                            .fillMaxWidth()
                                            .weight(item.manual.toFloat())
                                            .background(sem.linkBlue),
                                    )
                                }
                            }
                        } else if (!isFuture) {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(3.dp)
                                    .background(sem.subtleStroke),
                            )
                        }
                    }
                    Spacer(modifier = Modifier.height(5.dp))
                    // 底部星期标签
                    Box(
                        modifier = Modifier
                            .clip(CircleShape)
                            .background(
                                when {
                                    isSelected -> sem.inkPrimary
                                    isToday -> sem.linkBlueSoft
                                    else -> Color.Transparent
                                },
                            )
                            .padding(horizontal = 6.dp, vertical = 1.dp),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = WEEK_LABELS.getOrElse(idx) { item.day.takeLast(2) },
                            style = MaterialTheme.typography.labelSmall.copy(
                                fontSize = 10.5.sp,
                                fontWeight = if (isSelected || isToday) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = when {
                                isSelected -> MaterialTheme.colorScheme.background
                                isToday -> sem.linkBlue
                                isFuture -> sem.inkTertiary.copy(alpha = 0.55f)
                                else -> sem.inkTertiary
                            },
                        )
                    }
                }
            }
        }

        // 点击某天时展示细分胶囊提示
        if (selected != null) {
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = sem.iconWell,
                modifier = Modifier.fillMaxWidth(),
            ) {
                Text(
                    text = "${selected.day} · 随手记 ${selected.manual} · 提交 ${selected.git} · 完成待办 ${selected.todosDone}",
                    style = MaterialTheme.typography.labelSmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                )
            }
        }
    }
}

@Composable
private fun ChartLegendDot(label: String, color: Color) {
    val sem = LocalDaymarkSemantics.current
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(3.dp),
    ) {
        Box(
            modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(color),
        )
        Text(
            text = label,
            style = MaterialTheme.typography.labelSmall.copy(fontSize = 10.5.sp),
            color = sem.inkTertiary,
        )
    }
}

/**
 * 环形仪表盘（用于状态看板 CPU / 内存 / 系统盘可视化）：
 * - 260° 敞口极简圆环 + 柔和底轨 + 圆头端点 + 中心等宽数值。
 */
@Composable
fun CircularGaugeRing(
    label: String,
    valueText: String,
    subText: String,
    fraction: Float,
    ringColor: Color,
    icon: ImageVector,
    modifier: Modifier = Modifier,
    ringSize: Dp = 76.dp,
) {
    val sem = LocalDaymarkSemantics.current
    val reduced = LocalReducedMotion.current
    val animated by animateFloatAsState(
        targetValue = fraction.coerceIn(0f, 1f),
        animationSpec = tween(durationMillis = if (reduced) 0 else 460, easing = DaymarkMotion.EaseOut),
        label = "gaugeRing$label",
    )
    val trackColor = sem.iconWell

    Column(
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(5.dp),
    ) {
        Box(
            modifier = Modifier.size(ringSize),
            contentAlignment = Alignment.Center,
        ) {
            Canvas(modifier = Modifier.size(ringSize)) {
                val strokePx = 6.5.dp.toPx()
                val inset = strokePx / 2f
                val arcSize = Size(size.width - strokePx, size.height - strokePx)
                val topLeft = Offset(inset, inset)
                val startAngle = 140f
                val sweepTotal = 260f
                drawArc(
                    color = trackColor,
                    startAngle = startAngle,
                    sweepAngle = sweepTotal,
                    useCenter = false,
                    topLeft = topLeft,
                    size = arcSize,
                    style = Stroke(width = strokePx, cap = StrokeCap.Round),
                )
                if (animated > 0.005f) {
                    drawArc(
                        color = ringColor,
                        startAngle = startAngle,
                        sweepAngle = sweepTotal * animated,
                        useCenter = false,
                        topLeft = topLeft,
                        size = arcSize,
                        style = Stroke(width = strokePx, cap = StrokeCap.Round),
                    )
                }
            }
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = ringColor,
                    modifier = Modifier.size(14.dp),
                )
                Text(
                    text = valueText,
                    style = MaterialTheme.typography.titleSmall.copy(
                        fontWeight = FontWeight.Bold,
                        fontFeatureSettings = "tnum",
                    ),
                    color = sem.inkPrimary,
                    maxLines = 1,
                )
            }
        }
        Text(
            text = label,
            style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
            color = sem.inkPrimary,
            maxLines = 1,
        )
        if (subText.isNotBlank()) {
            Text(
                text = subText,
                style = MaterialTheme.typography.labelSmall.copy(
                    fontSize = 10.5.sp,
                    fontFeatureSettings = "tnum",
                ),
                color = sem.inkTertiary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

/** 首页遥测卡迷你圆环（32dp），一眼感知 CPU / 内存占用而无需文字换算。 */
@Composable
fun MiniRingMetric(
    percent: Int?,
    ringColor: Color,
    size: Dp = 30.dp,
) {
    val sem = LocalDaymarkSemantics.current
    val reduced = LocalReducedMotion.current
    val frac by animateFloatAsState(
        targetValue = ((percent ?: 0) / 100f).coerceIn(0f, 1f),
        animationSpec = tween(durationMillis = if (reduced) 0 else 360, easing = DaymarkMotion.EaseOut),
        label = "miniRing",
    )
    val track = sem.iconWell
    Box(modifier = Modifier.size(size), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.size(size)) {
            val strokePx = 3.2.dp.toPx()
            val inset = strokePx / 2f
            val arcSize = Size(this.size.width - strokePx, this.size.height - strokePx)
            drawArc(
                color = track,
                startAngle = -90f,
                sweepAngle = 360f,
                useCenter = false,
                topLeft = Offset(inset, inset),
                size = arcSize,
                style = Stroke(width = strokePx, cap = StrokeCap.Round),
            )
            if (percent != null && frac > 0.01f) {
                drawArc(
                    color = ringColor,
                    startAngle = -90f,
                    sweepAngle = 360f * frac,
                    useCenter = false,
                    topLeft = Offset(inset, inset),
                    size = arcSize,
                    style = Stroke(width = strokePx, cap = StrokeCap.Round),
                )
            }
        }
        Text(
            text = percent?.let { "$it" } ?: "-",
            style = MaterialTheme.typography.labelSmall.copy(
                fontSize = 9.5.sp,
                fontWeight = FontWeight.Bold,
                fontFeatureSettings = "tnum",
            ),
            color = sem.inkPrimary,
            maxLines = 1,
        )
    }
}

/**
 * 双线平滑趋势图（用于状态看板展示 CPU 与内存实时波动曲线）：
 * - 贝塞尔平滑曲线 + 柔和渐变填充 + 末端实心锚点。
 */
@Composable
fun DualTrendSparkline(
    cpuSamples: List<Int>,
    memSamples: List<Int>,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val cpuColor = sem.linkBlue
    val memColor = sem.onlineGreen
    val gridColor = sem.divider

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "实时资源趋势",
                style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Medium),
                color = sem.inkSecondary,
            )
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                ChartLegendDot("CPU", cpuColor)
                ChartLegendDot("内存", memColor)
            }
        }
        Canvas(
            modifier = Modifier
                .fillMaxWidth()
                .height(68.dp),
        ) {
            val w = size.width
            val h = size.height
            val padY = 6.dp.toPx()
            val usableH = (h - padY * 2f).coerceAtLeast(1f)

            // 两条柔和横向参考线（50% / 100%）
            drawLine(
                color = gridColor,
                start = Offset(0f, padY + usableH * 0.5f),
                end = Offset(w, padY + usableH * 0.5f),
                strokeWidth = 0.8.dp.toPx(),
            )
            drawLine(
                color = gridColor.copy(alpha = 0.7f),
                start = Offset(0f, h - 1f),
                end = Offset(w, h - 1f),
                strokeWidth = 0.8.dp.toPx(),
            )

            fun drawSeries(samples: List<Int>, lineColor: Color, withFill: Boolean) {
                if (samples.isEmpty()) return
                val pts = if (samples.size == 1) listOf(samples.first(), samples.first()) else samples
                val stepX = w / (pts.size - 1).coerceAtLeast(1)
                val offsets = pts.mapIndexed { idx, v ->
                    val clamped = v.coerceIn(0, 100) / 100f
                    Offset(idx * stepX, padY + usableH * (1f - clamped))
                }
                val linePath = Path().apply {
                    moveTo(offsets.first().x, offsets.first().y)
                    for (i in 1 until offsets.size) {
                        val prev = offsets[i - 1]
                        val curr = offsets[i]
                        val midX = (prev.x + curr.x) * 0.5f
                        cubicTo(midX, prev.y, midX, curr.y, curr.x, curr.y)
                    }
                }
                if (withFill) {
                    val fillPath = Path().apply {
                        addPath(linePath)
                        lineTo(offsets.last().x, h)
                        lineTo(offsets.first().x, h)
                        close()
                    }
                    drawPath(
                        path = fillPath,
                        brush = Brush.verticalGradient(
                            colors = listOf(lineColor.copy(alpha = 0.16f), Color.Transparent),
                            startY = padY,
                            endY = h,
                        ),
                    )
                }
                drawPath(
                    path = linePath,
                    color = lineColor,
                    style = Stroke(width = 2.dp.toPx(), cap = StrokeCap.Round),
                )
                val last = offsets.last()
                drawCircle(color = lineColor, radius = 3.2.dp.toPx(), center = last)
            }

            drawSeries(memSamples, memColor, withFill = false)
            drawSeries(cpuSamples, cpuColor, withFill = true)
        }
    }
}

/** 站点监控延迟横向迷你比例条（直观对比各站点响应速度）。 */
@Composable
fun LatencyMiniBar(
    latencyMs: Double,
    maxLatencyMs: Double,
    barColor: Color,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val frac = (latencyMs / maxLatencyMs.coerceAtLeast(100.0)).toFloat().coerceIn(0.08f, 1f)
    Box(
        modifier = modifier
            .width(56.dp)
            .height(5.dp)
            .clip(CircleShape)
            .background(sem.iconWell),
    ) {
        Box(
            modifier = Modifier
                .fillMaxWidth(frac)
                .height(5.dp)
                .clip(CircleShape)
                .background(barColor),
        )
    }
}
