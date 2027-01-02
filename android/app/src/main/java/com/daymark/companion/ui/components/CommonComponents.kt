package com.daymark.companion.ui.components

import androidx.compose.animation.Crossfade
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.KeyboardArrowRight
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.Bolt
import androidx.compose.material.icons.outlined.ContentPaste
import androidx.compose.material.icons.outlined.DocumentScanner
import androidx.compose.material.icons.outlined.Inbox
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Smartphone
import androidx.compose.material.icons.outlined.Terminal
import androidx.compose.material.icons.rounded.ArrowDownward
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.pulltorefresh.rememberPullToRefreshState
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalDaymarkSemantics
import com.daymark.companion.ui.theme.LocalReducedMotion
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale

/** 极简大标题顶栏：清晰克制，右侧操作区保底 48×48dp 热区。 */
@Composable
fun MinimalTopHeader(
    title: String,
    subtitle: String? = null,
    trailing: (@Composable () -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 20.dp, end = 10.dp, top = 12.dp, bottom = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = MaterialTheme.typography.headlineLarge,
                color = sem.inkPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (!subtitle.isNullOrBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(top = 2.dp),
                )
            }
        }
        trailing?.invoke()
    }
}

/** 极简分组标题：紧贴下方分组卡片，上方留白大于下方，节奏清晰。 */
@Composable
fun MinimalSectionTitle(
    title: String,
    count: Int? = null,
    trailing: (@Composable () -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 22.dp, end = 16.dp, top = 18.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(
                text = title,
                style = MaterialTheme.typography.labelLarge.copy(fontWeight = FontWeight.Medium),
                color = sem.inkSecondary,
            )
            if (count != null && count > 0) {
                Text(
                    text = "$count",
                    style = MaterialTheme.typography.labelMedium.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
        trailing?.invoke()
    }
}

/** 精致分组卡片（0.5dp 精细描边 + 温润画布反差，单一层次声明、干净利落）。 */
@Composable
fun GroupedListCard(
    modifier: Modifier = Modifier,
    cornerRadius: Dp = 16.dp,
    content: @Composable ColumnScope.() -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp),
        shape = RoundedCornerShape(cornerRadius),
        color = sem.cardSurface,
        border = BorderStroke(0.5.dp, sem.subtleStroke),
        shadowElevation = 0.dp,
    ) {
        Column(content = content)
    }
}

/** 虚拟化 LazyColumn 分组卡片行圆角（视觉等同 GroupedListCard，支持万级数据流畅滚动）。 */
fun groupedRowShape(index: Int, count: Int, cornerRadius: Dp = 16.dp): RoundedCornerShape {
    return when {
        count <= 1 -> RoundedCornerShape(cornerRadius)
        index == 0 -> RoundedCornerShape(topStart = cornerRadius, topEnd = cornerRadius)
        index == count - 1 -> RoundedCornerShape(bottomStart = cornerRadius, bottomEnd = cornerRadius)
        else -> RoundedCornerShape(0.dp)
    }
}

/** 极细 0.5dp 分割线（startIndent 严格对齐文字左边缘）。 */
@Composable
fun HairlineDivider(startIndent: Dp = 16.dp, endIndent: Dp = 16.dp) {
    HorizontalDivider(
        modifier = Modifier.padding(start = startIndent, end = endIndent),
        thickness = 0.5.dp,
        color = LocalDaymarkSemantics.current.divider,
    )
}

/** 统一尺寸的柔和圆角图标槽（36dp，圆角 10.5dp，带细腻描边提升立体质感）。 */
@Composable
fun IconSquircle(
    icon: ImageVector,
    contentDescription: String? = null,
    tint: Color = LocalDaymarkSemantics.current.inkSecondary,
    containerColor: Color = LocalDaymarkSemantics.current.iconWell,
    size: Dp = 36.dp,
    iconSize: Dp = 19.dp,
    cornerRadius: Dp = 10.5.dp,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Surface(
        modifier = modifier.size(size),
        shape = RoundedCornerShape(cornerRadius),
        color = containerColor,
        border = BorderStroke(0.5.dp, sem.subtleStroke.copy(alpha = 0.55f)),
        shadowElevation = 0.dp,
    ) {
        Box(contentAlignment = Alignment.Center) {
            Icon(
                imageVector = icon,
                contentDescription = contentDescription,
                tint = tint,
                modifier = Modifier.size(iconSize),
            )
        }
    }
}

/** 带完整 360° 丝滑旋转 + 触觉反馈 + 按压微弹的刷新按钮（即使 2ms 局域网响应也清晰有手感）。 */
@Composable
fun AnimatedRefreshButton(
    refreshing: Boolean,
    onClick: () -> Unit,
    contentDescription: String = "刷新",
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()

    var spinTrigger by remember { mutableIntStateOf(0) }
    var spinning by remember { mutableStateOf(false) }
    val rotation = remember { Animatable(0f) }

    LaunchedEffect(spinTrigger, refreshing) {
        if (spinTrigger == 0 && !refreshing) return@LaunchedEffect
        if (reduced) return@LaunchedEffect
        spinning = true
        // 至少完整转满一圈 360°（520ms EaseOut），如果仍在加载则继续连贯旋转
        do {
            val target = rotation.value + 360f
            rotation.animateTo(
                targetValue = target,
                animationSpec = tween(durationMillis = 520, easing = DaymarkMotion.EaseOut),
            )
            if (rotation.value >= 3600f) rotation.snapTo(rotation.value % 360f)
        } while (refreshing)
        spinning = false
    }

    val scale by animateFloatAsState(
        targetValue = if (pressed && !reduced) 0.86f else 1f,
        animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
        label = "refreshScale",
    )
    val bg by animateColorAsState(
        targetValue = if (spinning || pressed) sem.iconWell else Color.Transparent,
        animationSpec = tween(DaymarkMotion.STATE_MS),
        label = "refreshBg",
    )
    val tint by animateColorAsState(
        targetValue = if (spinning) sem.linkBlue else sem.inkPrimary,
        animationSpec = tween(DaymarkMotion.STATE_MS),
        label = "refreshTint",
    )

    Box(
        modifier = modifier
            .size(44.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clip(CircleShape)
            .background(bg)
            .clickable(
                interactionSource = interaction,
                indication = null,
            ) {
                haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                spinTrigger++
                onClick()
            },
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            imageVector = Icons.Rounded.Refresh,
            contentDescription = contentDescription,
            tint = tint,
            modifier = Modifier
                .size(21.dp)
                .graphicsLayer { rotationZ = rotation.value },
        )
    }
}

/** 带轻量按压回弹（0.96f / 120ms ease-out）的自定义交互容器。 */
@Composable
fun PressablePillButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    containerColor: Color = LocalDaymarkSemantics.current.cardSurface,
    border: BorderStroke? = BorderStroke(0.5.dp, LocalDaymarkSemantics.current.subtleStroke),
    shape: androidx.compose.ui.graphics.Shape = CircleShape,
    content: @Composable () -> Unit,
) {
    val reduced = LocalReducedMotion.current
    val haptic = LocalHapticFeedback.current
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed && enabled && !reduced) 0.94f else 1f,
        animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
        label = "pillScale",
    )

    Surface(
        onClick = {
            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
            onClick()
        },
        enabled = enabled,
        interactionSource = interaction,
        modifier = modifier.graphicsLayer {
            scaleX = scale
            scaleY = scale
        },
        shape = shape,
        color = containerColor,
        border = border,
        shadowElevation = 0.dp,
    ) {
        Box(contentAlignment = Alignment.Center) { content() }
    }
}

/** 极简分段控制条（支持可选数量标签，切换流畅 190ms ease-out）。 */
@Composable
fun MinimalSegmentedBar(
    options: List<String>,
    selectedIndex: Int,
    onSelect: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val safeIndex = selectedIndex.coerceIn(0, (options.size - 1).coerceAtLeast(0))

    Box(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp)
            .clip(RoundedCornerShape(11.dp))
            .background(sem.pillTrack)
            .padding(3.dp),
    ) {
        BoxWithConstraints(
            modifier = Modifier
                .fillMaxWidth()
                .height(34.dp),
        ) {
            val count = options.size.coerceAtLeast(1)
            val segWidth = maxWidth / count
            val thumbOffsetX by animateDpAsState(
                targetValue = segWidth * safeIndex,
                animationSpec = if (reduced) {
                    tween(0)
                } else {
                    spring(
                        dampingRatio = 0.80f,
                        stiffness = 500f,
                    )
                },
                label = "segThumbX",
            )

            // 弹簧滑动白底滑块（仿 iOS UISegmentedControl 手感）
            Surface(
                modifier = Modifier
                    .offset(x = thumbOffsetX)
                    .width(segWidth)
                    .height(34.dp),
                shape = RoundedCornerShape(8.5.dp),
                color = sem.cardSurface,
                border = BorderStroke(0.5.dp, sem.subtleStroke),
                shadowElevation = 1.dp,
            ) {}

            Row(modifier = Modifier.fillMaxSize()) {
                options.forEachIndexed { idx, label ->
                    val selected = idx == safeIndex
                    val fg by animateColorAsState(
                        targetValue = if (selected) sem.inkPrimary else sem.inkSecondary,
                        animationSpec = tween(DaymarkMotion.STATE_MS),
                        label = "segFg$idx",
                    )
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .height(34.dp)
                            .clip(RoundedCornerShape(8.5.dp))
                            .clickable(
                                interactionSource = remember { MutableInteractionSource() },
                                indication = null,
                            ) {
                                if (!selected) {
                                    haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                                    onSelect(idx)
                                }
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelLarge.copy(
                                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium,
                            ),
                            color = fg,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
        }
    }
}

/** 底部统一悬浮输入胶囊 + 48dp 圆形操作按钮（键盘弹出自动上浮）。 */
@Composable
fun FloatingInputBar(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    actionIcon: ImageVector,
    actionContentDescription: String,
    actionTint: Color,
    onActionClick: () -> Unit,
    leadingContent: (@Composable () -> Unit)? = null,
    onSubmit: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        Surface(
            modifier = Modifier
                .weight(1f)
                .height(48.dp),
            shape = CircleShape,
            color = sem.cardSurface,
            border = BorderStroke(0.5.dp, sem.subtleStroke),
            shadowElevation = 0.dp,
        ) {
            Row(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (leadingContent != null) {
                    leadingContent()
                    Spacer(modifier = Modifier.width(10.dp))
                }
                Box(modifier = Modifier.weight(1f), contentAlignment = Alignment.CenterStart) {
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
                        keyboardOptions = KeyboardOptions(
                            imeAction = if (onSubmit != null) ImeAction.Send else ImeAction.Default,
                        ),
                        keyboardActions = KeyboardActions(onSend = { onSubmit?.invoke() }),
                        modifier = Modifier.fillMaxWidth(),
                    )
                }
                if (value.isNotEmpty()) {
                    Box(
                        modifier = Modifier
                            .size(32.dp)
                            .clip(CircleShape)
                            .clickable { onValueChange("") },
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            Icons.Rounded.Close,
                            contentDescription = "清空",
                            tint = sem.inkTertiary,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                }
            }
        }

        PressablePillButton(
            onClick = onActionClick,
            modifier = Modifier.size(48.dp),
        ) {
            Icon(
                imageVector = actionIcon,
                contentDescription = actionContentDescription,
                tint = actionTint,
                modifier = Modifier.size(21.dp),
            )
        }
    }
}

/** 极简蓝字 `+ 操作` 文本行。 */
@Composable
fun InlineLinkRow(
    icon: ImageVector,
    label: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 20.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = icon,
            contentDescription = null,
            tint = sem.linkBlue,
            modifier = Modifier.size(19.dp),
        )
        Spacer(modifier = Modifier.width(14.dp))
        Text(
            text = label,
            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
            color = sem.linkBlue,
        )
    }
}

/** iOS 风格绿色滑块开关。 */
@Composable
fun IosSwitch(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Switch(
        checked = checked,
        onCheckedChange = onCheckedChange,
        colors = SwitchDefaults.colors(
            checkedThumbColor = Color.White,
            checkedTrackColor = sem.switchGreen,
            uncheckedThumbColor = Color.White,
            uncheckedTrackColor = sem.pillTrack,
            uncheckedBorderColor = Color.Transparent,
        ),
    )
}

/** 克制干净的空状态（柔圆图标 + 清晰标题 + 单行引导）。 */
@Composable
fun EmptyStateView(
    icon: ImageVector,
    title: String,
    subtitle: String,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    Column(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 36.dp, vertical = 56.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(
            modifier = Modifier
                .size(52.dp)
                .clip(CircleShape)
                .background(sem.pillTrack),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = sem.inkSecondary,
                modifier = Modifier.size(24.dp),
            )
        }
        Spacer(modifier = Modifier.height(4.dp))
        Text(
            text = title,
            style = MaterialTheme.typography.titleMedium,
            color = sem.inkPrimary,
            textAlign = TextAlign.Center,
        )
        Text(
            text = subtitle,
            style = MaterialTheme.typography.bodySmall,
            color = sem.inkSecondary,
            textAlign = TextAlign.Center,
        )
    }
}

/**
 * 旗舰级极简下拉刷新容器（对标 iOS / Linear 物理阻尼下拉）：
 * - 下拉时整个内容区随手指弹性下移，在顶部自然露出「↓ 下拉刷新 → ↑ 释放刷新」轻胶囊，绝不遮挡正文；
 * - 越过阈值给一次精准触觉反馈；
 * - 松手后内容回弹，由页面直接以 0.3s Crossfade 切入全页 1:1 骨架屏，拒绝生硬悬浮转圈球。
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DaymarkPullRefresh(
    isRefreshing: Boolean,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    content: @Composable androidx.compose.foundation.layout.BoxScope.() -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val reduced = LocalReducedMotion.current
    val state = rememberPullToRefreshState()

    var crossed by remember { mutableStateOf(false) }
    val fraction = state.distanceFraction.coerceAtLeast(0f)
    LaunchedEffect(fraction >= 1f, isRefreshing) {
        if (fraction >= 1f && !crossed && !isRefreshing) {
            crossed = true
            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
        } else if (fraction < 0.15f) {
            crossed = false
        }
    }

    // 弹性下移距离（阻尼缓动），松手进入刷新态后平滑回弹归零
    val targetShiftDp = if (!isRefreshing && !reduced) {
        val damped = if (fraction <= 1f) fraction else 1f + (fraction - 1f) * 0.35f
        (damped.coerceAtMost(1.35f) * 48f).dp
    } else {
        0.dp
    }
    val contentShift by animateDpAsState(
        targetValue = targetShiftDp,
        animationSpec = spring(
            dampingRatio = Spring.DampingRatioNoBouncy,
            stiffness = Spring.StiffnessMediumLow,
        ),
        label = "pullContentShift",
    )

    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = {
            haptic.performHapticFeedback(HapticFeedbackType.TextHandleMove)
            onRefresh()
        },
        state = state,
        modifier = modifier,
        indicator = {
            if (!isRefreshing && fraction > 0.08f) {
                val ready = fraction >= 1f
                val arrowRot by animateFloatAsState(
                    targetValue = if (ready) 180f else 0f,
                    animationSpec = tween(DaymarkMotion.PRESS_MS, easing = DaymarkMotion.EaseOut),
                    label = "pullArrow",
                )
                val pillAlpha = ((fraction - 0.08f) / 0.42f).coerceIn(0f, 1f)
                Box(
                    modifier = Modifier
                        .align(Alignment.TopCenter)
                        .fillMaxWidth()
                        .height(48.dp)
                        .graphicsLayer { alpha = pillAlpha },
                    contentAlignment = Alignment.Center,
                ) {
                    Surface(
                        shape = CircleShape,
                        color = sem.cardSurface,
                        border = BorderStroke(0.5.dp, sem.subtleStroke),
                        shadowElevation = 0.5.dp,
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Icon(
                                imageVector = Icons.Rounded.ArrowDownward,
                                contentDescription = null,
                                tint = if (ready) sem.linkBlue else sem.inkSecondary,
                                modifier = Modifier
                                    .size(14.dp)
                                    .graphicsLayer { rotationZ = arrowRot },
                            )
                            Text(
                                text = if (ready) "释放刷新" else "下拉刷新",
                                style = MaterialTheme.typography.labelSmall.copy(
                                    fontWeight = if (ready) FontWeight.SemiBold else FontWeight.Medium,
                                ),
                                color = if (ready) sem.linkBlue else sem.inkSecondary,
                            )
                        }
                    }
                }
            }
        },
        content = {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .graphicsLayer { translationY = contentShift.toPx() },
                content = content,
            )
        },
    )
}

/** 共享扫光画刷：1150ms 从容宽光带斜向扫过整页，自动尊重系统「减少动态效果」设置。 */
@Composable
fun rememberShimmerBrush(durationMs: Int = 1150): Brush {
    val sem = LocalDaymarkSemantics.current
    val reduced = LocalReducedMotion.current
    if (reduced) return SolidColor(sem.skeletonBase)
    val transition = rememberInfiniteTransition(label = "daymarkShimmer")
    val shift by transition.animateFloat(
        initialValue = -560f,
        targetValue = 1640f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = durationMs.coerceAtLeast(600), easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "shimmerOffset",
    )
    return Brush.linearGradient(
        colors = listOf(
            sem.skeletonBase,
            sem.skeletonBase,
            sem.skeletonHighlight,
            sem.skeletonBase,
            sem.skeletonBase,
        ),
        start = Offset(shift, shift * 0.28f),
        end = Offset(shift + 560f, (shift + 560f) * 0.28f),
    )
}

@Composable
fun ShimmerLine(
    brush: Brush,
    height: Dp,
    cornerRadius: Dp = 6.dp,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .height(height)
            .clip(RoundedCornerShape(cornerRadius))
            .background(brush),
    )
}

/** 分组标题占位条（支持外部传入同步扫光 brush，确保整页同频扫光）。 */
@Composable
fun SectionTitleSkeleton(
    brush: Brush = rememberShimmerBrush(),
    titleWidth: Dp = 56.dp,
    showCount: Boolean = true,
    modifier: Modifier = Modifier,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .padding(start = 22.dp, end = 16.dp, top = 18.dp, bottom = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        ShimmerLine(brush = brush, height = 13.dp, cornerRadius = 5.dp, modifier = Modifier.width(titleWidth))
        if (showCount) {
            ShimmerLine(brush = brush, height = 11.dp, cornerRadius = 4.dp, modifier = Modifier.width(20.dp))
        }
    }
}

/** 列表底部统一分页指示器：加载中扫光提示 / 上滑加载更多 / 失败重试 / 已显示全部。 */
@Composable
fun PaginationFooter(
    hasMore: Boolean,
    loadingMore: Boolean,
    error: String? = null,
    itemCount: Int,
    totalCount: Int? = null,
    minDoneHintCount: Int = 8,
    onLoadMore: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val sem = LocalDaymarkSemantics.current
    when {
        loadingMore -> {
            Row(
                modifier = modifier
                    .fillMaxWidth()
                    .padding(vertical = 18.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.Center,
            ) {
                CircularProgressIndicator(
                    modifier = Modifier.size(15.dp),
                    strokeWidth = 1.8.dp,
                    color = sem.inkSecondary,
                )
                Spacer(modifier = Modifier.width(8.dp))
                Text(
                    text = "正在加载更多…",
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkSecondary,
                )
            }
        }
        !error.isNullOrBlank() -> {
            Box(
                modifier = modifier
                    .fillMaxWidth()
                    .clickable(onClick = onLoadMore)
                    .padding(vertical = 16.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "$error · 点击重试",
                    style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                    color = sem.offlineRed,
                )
            }
        }
        hasMore -> {
            Box(
                modifier = modifier
                    .fillMaxWidth()
                    .clickable(onClick = onLoadMore)
                    .padding(vertical = 16.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "上滑或点击加载更多",
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkTertiary,
                )
            }
        }
        itemCount >= minDoneHintCount -> {
            val label = if (totalCount != null && totalCount > 0) "已显示全部 $totalCount 条" else "已显示全部 $itemCount 条"
            Box(
                modifier = modifier
                    .fillMaxWidth()
                    .padding(vertical = 16.dp),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = label,
                    style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                    color = sem.inkTertiary,
                )
            }
        }
    }
}

/** 0.3s 丝滑溶解切换骨架屏与真实内容（拒绝突兀闪切）。 */
@Composable
fun SkeletonCrossfade(
    showSkeleton: Boolean,
    skeleton: @Composable () -> Unit,
    content: @Composable () -> Unit,
    modifier: Modifier = Modifier,
) {
    val reduced = LocalReducedMotion.current
    Crossfade(
        targetState = showSkeleton,
        animationSpec = tween(
            durationMillis = if (reduced) 0 else 300,
            easing = DaymarkMotion.EaseOut,
        ),
        modifier = modifier,
        label = "skeletonCrossfade",
    ) { isSkeleton ->
        if (isSkeleton) skeleton() else content()
    }
}

/** 通用列表加载骨架屏（向后兼容保留）。 */
@Composable
fun SkeletonListCard(
    rowCount: Int = 3,
    modifier: Modifier = Modifier,
) {
    InboxSkeletonList(modifier = modifier)
}

/** 「互传」全页 1:1 骨架屏（整页同频扫光：电脑主机 + 快捷操作 4 宫格 + 电脑共享 + 电脑剪贴板）。 */
@Composable
fun TransferFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 16.dp),
    ) {
        // 1. 电脑连接区
        SectionTitleSkeleton(brush = brush, titleWidth = 34.dp, showCount = false)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp),
            verticalAlignment = Alignment.Top,
        ) {
            Box(
                modifier = Modifier
                    .padding(top = 7.dp)
                    .size(8.5.dp)
                    .clip(CircleShape)
                    .background(brush),
            )
            Spacer(modifier = Modifier.width(15.dp))
            Column(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    ShimmerLine(brush = brush, height = 15.dp, modifier = Modifier.width(86.dp))
                    ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.width(68.dp))
                }
                ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.width(142.dp))
            }
        }
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(16.dp)
                    .clip(CircleShape)
                    .background(brush),
            )
            Spacer(modifier = Modifier.width(14.dp))
            ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.width(72.dp))
        }

        // 2. 快捷操作 4 宫格
        SectionTitleSkeleton(brush = brush, titleWidth = 56.dp, showCount = false)
        GroupedListCard {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 6.dp, vertical = 16.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                repeat(4) {
                    Column(
                        modifier = Modifier.weight(1f),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(44.dp)
                                .clip(RoundedCornerShape(12.dp))
                                .background(brush),
                        )
                        ShimmerLine(brush = brush, height = 11.dp, cornerRadius = 4.dp, modifier = Modifier.width(44.dp))
                    }
                }
            }
        }

        // 3. 电脑共享
        SectionTitleSkeleton(brush = brush, titleWidth = 56.dp, showCount = true)
        SharedFilesSkeleton(rowCount = 2, brush = brush)

        // 4. 电脑剪贴板
        SectionTitleSkeleton(brush = brush, titleWidth = 68.dp, showCount = true)
        ClipboardSkeleton(rowCount = 4, brush = brush)
    }
}

/** 「待办」全页 1:1 骨架屏（铺满视口：7 条结构一致的圆形勾选框 + 标题 + 标签/备注）。 */
@Composable
fun TodoSkeletonList(
    rowCount: Int = 7,
    modifier: Modifier = Modifier,
) {
    val brush = rememberShimmerBrush()
    Column(modifier = modifier.fillMaxSize()) {
        SectionTitleSkeleton(brush = brush, titleWidth = 36.dp, showCount = true)
        GroupedListCard {
            val widths = listOf(0.68f, 0.52f, 0.78f, 0.58f, 0.72f, 0.46f, 0.64f)
            repeat(rowCount) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 58.dp, endIndent = 16.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 16.dp, end = 16.dp, top = 14.dp, bottom = 14.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Box(
                        modifier = Modifier
                            .padding(top = 1.dp, end = 16.dp)
                            .size(22.dp)
                            .clip(CircleShape)
                            .background(brush),
                    )
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        ShimmerLine(
                            brush = brush,
                            height = 15.dp,
                            cornerRadius = 6.dp,
                            modifier = Modifier.fillMaxWidth(widths[idx % widths.size]),
                        )
                        if (idx % 2 == 0) {
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                ShimmerLine(brush = brush, height = 16.dp, cornerRadius = 5.dp, modifier = Modifier.width(48.dp))
                                ShimmerLine(brush = brush, height = 16.dp, cornerRadius = 5.dp, modifier = Modifier.width(60.dp))
                            }
                        } else {
                            ShimmerLine(brush = brush, height = 12.dp, cornerRadius = 5.dp, modifier = Modifier.fillMaxWidth(0.38f))
                        }
                    }
                }
            }
        }
    }
}

/** 「收件箱」全页 1:1 骨架屏（铺满视口：两个日期分组卡，同频扫光）。 */
@Composable
fun InboxSkeletonList(
    modifier: Modifier = Modifier,
) {
    val brush = rememberShimmerBrush()
    Column(modifier = modifier.fillMaxSize()) {
        listOf(3 to listOf(0.72f, 0.56f, 0.80f), 3 to listOf(0.64f, 0.76f, 0.50f)).forEach { (count, widths) ->
            SectionTitleSkeleton(brush = brush, titleWidth = 36.dp, showCount = true)
            GroupedListCard {
                repeat(count) { idx ->
                    if (idx > 0) HairlineDivider(startIndent = 64.dp, endIndent = 16.dp)
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = 16.dp, end = 16.dp, top = 13.dp, bottom = 13.dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Box(
                            modifier = Modifier
                                .size(36.dp)
                                .clip(RoundedCornerShape(10.dp))
                                .background(brush),
                        )
                        Spacer(modifier = Modifier.width(12.dp))
                        Column(
                            modifier = Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(7.dp),
                        ) {
                            ShimmerLine(
                                brush = brush,
                                height = 15.dp,
                                cornerRadius = 6.dp,
                                modifier = Modifier.fillMaxWidth(widths[idx % widths.size]),
                            )
                            if (idx == 1) {
                                ShimmerLine(
                                    brush = brush,
                                    height = 12.dp,
                                    cornerRadius = 5.dp,
                                    modifier = Modifier.fillMaxWidth(0.86f),
                                )
                            }
                            ShimmerLine(
                                brush = brush,
                                height = 11.dp,
                                cornerRadius = 5.dp,
                                modifier = Modifier.fillMaxWidth(0.34f),
                            )
                        }
                        Spacer(modifier = Modifier.width(10.dp))
                        ShimmerLine(
                            brush = brush,
                            height = 6.dp,
                            cornerRadius = 3.dp,
                            modifier = Modifier
                                .padding(top = 12.dp)
                                .width(18.dp),
                        )
                    }
                }
            }
        }
    }
}

/** 「日报速记」全页 1:1 骨架屏（今日记录输入卡 + 快捷标签 + 提交区 + 今日已记条目）。 */
@Composable
fun DailyFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(modifier = modifier.fillMaxSize()) {
        SectionTitleSkeleton(brush = brush, titleWidth = 56.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                ShimmerLine(brush = brush, height = 16.dp, modifier = Modifier.fillMaxWidth(0.32f))
                HairlineDivider(startIndent = 0.dp, endIndent = 0.dp)
                ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(0.88f))
                ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(0.66f))
                Spacer(modifier = Modifier.height(64.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    repeat(5) {
                        ShimmerLine(brush = brush, height = 28.dp, cornerRadius = 99.dp, modifier = Modifier.width(52.dp))
                    }
                }
            }
        }
        Spacer(modifier = Modifier.height(14.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 20.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.width(120.dp))
            ShimmerLine(brush = brush, height = 44.dp, cornerRadius = 12.dp, modifier = Modifier.width(112.dp))
        }
        SectionTitleSkeleton(brush = brush, titleWidth = 56.dp, showCount = true)
        GroupedListCard {
            repeat(3) { idx ->
                if (idx > 0) HairlineDivider()
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 13.dp),
                    verticalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(0.55f))
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(40.dp))
                    }
                    ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.fillMaxWidth(0.82f))
                }
            }
        }
    }
}

/** 「开发日志」全页 1:1 骨架屏（铺满视口：7 行日历块 + 标题 + 字数 + 两行摘要 + 箭头）。 */
@Composable
fun DevlogSkeletonList(
    rowCount: Int = 7,
    modifier: Modifier = Modifier,
) {
    val brush = rememberShimmerBrush()
    Column(modifier = modifier.fillMaxSize()) {
        SectionTitleSkeleton(brush = brush, titleWidth = 56.dp, showCount = true)
        GroupedListCard {
            val titleWidths = listOf(0.42f, 0.38f, 0.46f, 0.40f, 0.44f, 0.36f, 0.42f)
            val line2Widths = listOf(0.84f, 0.68f, 0.76f, 0.58f, 0.80f, 0.64f, 0.72f)
            repeat(rowCount) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 74.dp, endIndent = 16.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 16.dp, end = 12.dp, top = 13.dp, bottom = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        modifier = Modifier
                            .size(46.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(brush),
                    )
                    Spacer(modifier = Modifier.width(12.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            ShimmerLine(
                                brush = brush,
                                height = 15.dp,
                                cornerRadius = 6.dp,
                                modifier = Modifier.fillMaxWidth(titleWidths[idx % titleWidths.size]),
                            )
                            ShimmerLine(
                                brush = brush,
                                height = 11.dp,
                                cornerRadius = 4.dp,
                                modifier = Modifier.width(38.dp),
                            )
                        }
                        ShimmerLine(brush = brush, height = 11.dp, cornerRadius = 5.dp, modifier = Modifier.fillMaxWidth(0.95f))
                        ShimmerLine(brush = brush, height = 11.dp, cornerRadius = 5.dp, modifier = Modifier.fillMaxWidth(line2Widths[idx % line2Widths.size]))
                    }
                    Spacer(modifier = Modifier.width(8.dp))
                    Box(
                        modifier = Modifier
                            .size(width = 8.dp, height = 14.dp)
                            .clip(RoundedCornerShape(4.dp))
                            .background(brush),
                    )
                }
            }
        }
    }
}

/** 「电脑遥控」全页 1:1 骨架屏（整页 4 张卡片同频扫光：画面与状态 + 媒体与音量 + 8 键区 + 电源唤醒）。 */
@Composable
fun RemoteFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 24.dp),
    ) {
        // 1. 电脑画面与状态卡
        SectionTitleSkeleton(brush = brush, titleWidth = 84.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(
                        modifier = Modifier
                            .size(8.5.dp)
                            .clip(CircleShape)
                            .background(brush),
                    )
                    Spacer(modifier = Modifier.width(10.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 15.dp, modifier = Modifier.fillMaxWidth(0.34f))
                        ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.fillMaxWidth(0.72f))
                    }
                }
                ShimmerLine(brush = brush, height = 44.dp, cornerRadius = 12.dp, modifier = Modifier.fillMaxWidth())
            }
        }

        // 2. 媒体与音量卡
        SectionTitleSkeleton(brush = brush, titleWidth = 64.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 18.dp, vertical = 18.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(26.dp),
                ) {
                    Box(modifier = Modifier.size(50.dp).clip(CircleShape).background(brush))
                    Box(modifier = Modifier.size(66.dp).clip(CircleShape).background(brush))
                    Box(modifier = Modifier.size(50.dp).clip(CircleShape).background(brush))
                }
                ShimmerLine(brush = brush, height = 46.dp, cornerRadius = 99.dp, modifier = Modifier.fillMaxWidth())
            }
        }

        // 3. 演示与快捷按键 2×4 矩阵
        SectionTitleSkeleton(brush = brush, titleWidth = 88.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(12.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                repeat(2) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        repeat(4) {
                            ShimmerLine(brush = brush, height = 62.dp, cornerRadius = 12.dp, modifier = Modifier.weight(1f))
                        }
                    }
                }
            }
        }

        // 4. 电源与远程唤醒
        SectionTitleSkeleton(brush = brush, titleWidth = 88.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                ShimmerLine(brush = brush, height = 46.dp, cornerRadius = 12.dp, modifier = Modifier.fillMaxWidth())
                repeat(2) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 46.dp, cornerRadius = 12.dp, modifier = Modifier.weight(1f))
                        ShimmerLine(brush = brush, height = 46.dp, cornerRadius = 12.dp, modifier = Modifier.weight(1f))
                    }
                }
            }
        }
    }
}

/** 与「开发日志阅读弹窗」正文一致的骨架屏。 */
@Composable
fun DevlogArticleSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        ShimmerLine(brush = brush, height = 16.dp, modifier = Modifier.fillMaxWidth(0.42f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.96f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.88f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.74f))
        Spacer(modifier = Modifier.height(6.dp))
        ShimmerLine(brush = brush, height = 16.dp, modifier = Modifier.fillMaxWidth(0.34f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.92f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.62f))
    }
}

/** 「笔记」列表区域 1:1 骨架屏（搜索栏与分组筛选条已固定在上方，此处与下方列表严格 1:1 同频扫光）。 */
@Composable
fun NotesFullPageSkeleton(
    rowCount: Int = 6,
    modifier: Modifier = Modifier,
) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 20.dp),
    ) {
        SectionTitleSkeleton(brush = brush, titleWidth = 60.dp, showCount = true)
        GroupedListCard {
            repeat(rowCount) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        ShimmerLine(
                            brush = brush,
                            height = 15.dp,
                            modifier = Modifier.fillMaxWidth(if (idx % 2 == 0) 0.56f else 0.44f),
                        )
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(48.dp))
                    }
                    ShimmerLine(
                        brush = brush,
                        height = 12.dp,
                        modifier = Modifier.fillMaxWidth(if (idx % 3 == 0) 0.90f else 0.78f),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ShimmerLine(brush = brush, height = 18.dp, cornerRadius = 99.dp, modifier = Modifier.width(46.dp))
                        ShimmerLine(brush = brush, height = 18.dp, cornerRadius = 99.dp, modifier = Modifier.width(38.dp))
                    }
                }
            }
        }
    }
}

/** 「笔记详情页」整页 1:1 同步扫光骨架屏（标题元数据 + 正文段落 + 代码块占位）。 */
@Composable
fun NoteDetailFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp, vertical = 18.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.width(148.dp))
        ShimmerLine(brush = brush, height = 24.dp, cornerRadius = 8.dp, modifier = Modifier.fillMaxWidth(0.76f))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            ShimmerLine(brush = brush, height = 22.dp, cornerRadius = 99.dp, modifier = Modifier.width(56.dp))
            ShimmerLine(brush = brush, height = 22.dp, cornerRadius = 99.dp, modifier = Modifier.width(48.dp))
        }
        Spacer(modifier = Modifier.height(6.dp))
        ShimmerLine(brush = brush, height = 16.dp, modifier = Modifier.fillMaxWidth(0.42f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.96f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.90f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.72f))
        Spacer(modifier = Modifier.height(6.dp))
        ShimmerLine(brush = brush, height = 92.dp, cornerRadius = 12.dp, modifier = Modifier.fillMaxWidth())
        Spacer(modifier = Modifier.height(6.dp))
        ShimmerLine(brush = brush, height = 16.dp, modifier = Modifier.fillMaxWidth(0.36f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.94f))
        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.84f))
    }
}

/** 「状态与监控」全页 1:1 骨架屏（整页同频扫光：电脑资源卡 + 站点监控卡 + 后台媒体任务卡）。 */
@Composable
fun DashboardFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 24.dp),
    ) {
        // 1. 电脑资源卡
        SectionTitleSkeleton(brush = brush, titleWidth = 64.dp, showCount = false)
        GroupedListCard {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                repeat(3) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.width(68.dp))
                            ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.width(84.dp))
                        }
                        ShimmerLine(brush = brush, height = 6.dp, cornerRadius = 99.dp, modifier = Modifier.fillMaxWidth())
                    }
                }
            }
        }

        // 2. 站点监控卡
        SectionTitleSkeleton(brush = brush, titleWidth = 64.dp, showCount = true)
        GroupedListCard {
            repeat(3) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 38.dp, endIndent = 16.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(modifier = Modifier.size(9.dp).clip(CircleShape).background(brush))
                    Spacer(modifier = Modifier.width(12.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(0.46f))
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.fillMaxWidth(0.66f))
                    }
                    ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.width(42.dp))
                }
            }
        }

        // 3. 后台媒体任务卡
        SectionTitleSkeleton(brush = brush, titleWidth = 84.dp, showCount = true)
        GroupedListCard {
            repeat(3) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(0.48f))
                        ShimmerLine(brush = brush, height = 18.dp, cornerRadius = 99.dp, modifier = Modifier.width(44.dp))
                    }
                    ShimmerLine(brush = brush, height = 5.dp, cornerRadius = 99.dp, modifier = Modifier.fillMaxWidth())
                }
            }
        }
    }
}

/** 自动化任务页全页 1:1 骨架屏（整页共享同频扫光）。 */
@Composable
fun AutoTasksFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 16.dp),
    ) {
        SectionTitleSkeleton(brush = brush, titleWidth = 76.dp, showCount = true)
        GroupedListCard {
            repeat(4) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 15.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(7.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 15.dp, modifier = Modifier.fillMaxWidth(0.54f))
                        ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.fillMaxWidth(0.82f))
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(96.dp))
                    }
                    Spacer(modifier = Modifier.width(12.dp))
                    ShimmerLine(brush = brush, height = 34.dp, cornerRadius = 99.dp, modifier = Modifier.width(68.dp))
                }
            }
        }
    }
}

/** 授权目录浏览页全页 1:1 骨架屏（整页共享同频扫光）。 */
@Composable
fun BrowseFilesFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(bottom = 16.dp),
    ) {
        SectionTitleSkeleton(brush = brush, titleWidth = 68.dp, showCount = true)
        GroupedListCard {
            val widths = listOf(0.58f, 0.72f, 0.46f, 0.66f, 0.52f)
            repeat(5) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 64.dp, endIndent = 16.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 13.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(
                        modifier = Modifier
                            .size(38.dp)
                            .clip(RoundedCornerShape(10.dp))
                            .background(brush),
                    )
                    Spacer(modifier = Modifier.width(12.dp))
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(widths[idx % widths.size]))
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(88.dp))
                    }
                    Spacer(modifier = Modifier.width(10.dp))
                    ShimmerLine(brush = brush, height = 28.dp, cornerRadius = 99.dp, modifier = Modifier.width(48.dp))
                }
            }
        }
    }
}

/** 首页全页 1:1 同步扫光骨架屏（AI 速记入口 + 快捷操作 + 今日待办 + 电脑概览 + 最近笔记）。 */
@Composable
fun HomeFullPageSkeleton(modifier: Modifier = Modifier) {
    val brush = rememberShimmerBrush()
    Column(
        modifier = modifier
            .fillMaxSize()
            .padding(top = 4.dp, bottom = 16.dp),
    ) {
        // 1. 顶部 AI + 语音速记胶囊
        GroupedListCard(cornerRadius = 18.dp) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(modifier = Modifier.size(20.dp).clip(CircleShape).background(brush))
                Spacer(modifier = Modifier.width(10.dp))
                ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.weight(1f))
                Spacer(modifier = Modifier.width(12.dp))
                Box(modifier = Modifier.size(34.dp).clip(CircleShape).background(brush))
            }
        }

        Spacer(modifier = Modifier.height(12.dp))

        // 2. 快捷动作 4 栏
        GroupedListCard {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 8.dp, vertical = 14.dp),
                horizontalArrangement = Arrangement.SpaceEvenly,
            ) {
                repeat(4) {
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Box(modifier = Modifier.size(38.dp).clip(RoundedCornerShape(11.dp)).background(brush))
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(42.dp))
                    }
                }
            }
        }

        // 3. 今日待办卡片
        SectionTitleSkeleton(brush = brush, titleWidth = 64.dp, showCount = true)
        GroupedListCard {
            val widths = listOf(0.76f, 0.58f, 0.68f)
            repeat(3) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 48.dp)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Box(modifier = Modifier.size(20.dp).clip(CircleShape).background(brush))
                    Spacer(modifier = Modifier.width(12.dp))
                    ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(widths[idx]))
                }
            }
        }

        // 4. 电脑与监控概览
        SectionTitleSkeleton(brush = brush, titleWidth = 76.dp, showCount = false)
        GroupedListCard {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 15.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                repeat(3) {
                    Column(
                        modifier = Modifier.weight(1f),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(38.dp))
                        ShimmerLine(brush = brush, height = 17.dp, modifier = Modifier.width(52.dp))
                    }
                }
            }
        }

        // 5. 最近笔记
        SectionTitleSkeleton(brush = brush, titleWidth = 64.dp, showCount = false)
        GroupedListCard {
            repeat(2) { idx ->
                if (idx > 0) HairlineDivider(startIndent = 16.dp, endIndent = 16.dp)
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    ShimmerLine(brush = brush, height = 15.dp, modifier = Modifier.fillMaxWidth(if (idx == 0) 0.62f else 0.48f))
                    ShimmerLine(brush = brush, height = 12.dp, modifier = Modifier.fillMaxWidth(0.84f))
                }
            }
        }
    }
}

/** 与「电脑共享文件」列表 1:1 对应的骨架屏（支持传入同步 brush）。 */
@Composable
fun SharedFilesSkeleton(
    rowCount: Int = 2,
    brush: Brush = rememberShimmerBrush(),
    modifier: Modifier = Modifier,
) {
    GroupedListCard(modifier = modifier) {
        val widths = listOf(0.66f, 0.50f)
        repeat(rowCount) { idx ->
            if (idx > 0) HairlineDivider(startIndent = 68.dp)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(40.dp)
                        .clip(RoundedCornerShape(10.dp))
                        .background(brush),
                )
                Spacer(modifier = Modifier.width(12.dp))
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(7.dp),
                ) {
                    ShimmerLine(brush = brush, height = 15.dp, modifier = Modifier.fillMaxWidth(widths[idx % widths.size]))
                    ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.width(56.dp))
                }
                Spacer(modifier = Modifier.width(10.dp))
                ShimmerLine(brush = brush, height = 28.dp, cornerRadius = 99.dp, modifier = Modifier.width(52.dp))
            }
        }
    }
}

/** 与「电脑剪贴板」列表 1:1 对应的骨架屏（支持传入同步 brush）。 */
@Composable
fun ClipboardSkeleton(
    rowCount: Int = 3,
    brush: Brush = rememberShimmerBrush(),
    modifier: Modifier = Modifier,
) {
    GroupedListCard(modifier = modifier) {
        val widths = listOf(0.88f, 0.64f, 0.78f, 0.70f)
        repeat(rowCount) { idx ->
            if (idx > 0) HairlineDivider()
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 13.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(widths[idx % widths.size]))
                    if (idx % 2 == 0) {
                        ShimmerLine(brush = brush, height = 13.dp, modifier = Modifier.fillMaxWidth(0.48f))
                    }
                }
                Spacer(modifier = Modifier.width(14.dp))
                Box(
                    modifier = Modifier
                        .size(18.dp)
                        .clip(RoundedCornerShape(5.dp))
                        .background(brush),
                )
            }
        }
    }
}

/** 与「配对页・附近电脑」列表 1:1 对应的骨架屏（状态圆点 + 主机名 + IP:端口）。 */
@Composable
fun HostDiscoverySkeleton(
    rowCount: Int = 2,
    modifier: Modifier = Modifier,
) {
    val brush = rememberShimmerBrush()
    Column(modifier = modifier) {
        val widths = listOf(0.42f, 0.56f)
        repeat(rowCount) { idx ->
            if (idx > 0) HairlineDivider(startIndent = 40.dp)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 16.dp, vertical = 14.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Box(
                    modifier = Modifier
                        .size(8.5.dp)
                        .clip(CircleShape)
                        .background(brush),
                )
                Spacer(modifier = Modifier.width(14.dp))
                Column(
                    modifier = Modifier.weight(1f),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    ShimmerLine(brush = brush, height = 14.dp, modifier = Modifier.fillMaxWidth(widths[idx % widths.size]))
                    ShimmerLine(brush = brush, height = 11.dp, modifier = Modifier.fillMaxWidth(0.36f))
                }
            }
        }
    }
}

/** 状态小圆点（8dp，实时 SSE 在线时支持克制的呼吸光环，遵守系统减弱动效设置）。 */
@Composable
fun StatusDot(
    color: Color,
    modifier: Modifier = Modifier,
    pulsing: Boolean = false,
) {
    val reduced = LocalReducedMotion.current
    if (!pulsing || reduced) {
        Box(
            modifier = modifier
                .size(8.dp)
                .clip(CircleShape)
                .background(color),
        )
        return
    }
    val inf = rememberInfiniteTransition(label = "liveDotPulse")
    val ringScale by inf.animateFloat(
        initialValue = 1f,
        targetValue = 1.95f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1800, easing = DaymarkMotion.EaseOut),
            repeatMode = RepeatMode.Restart,
        ),
        label = "liveRingScale",
    )
    val ringAlpha by inf.animateFloat(
        initialValue = 0.36f,
        targetValue = 0f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 1800, easing = LinearEasing),
            repeatMode = RepeatMode.Restart,
        ),
        label = "liveRingAlpha",
    )
    Box(
        modifier = modifier.size(12.dp),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .size(7.5.dp)
                .graphicsLayer {
                    scaleX = ringScale
                    scaleY = ringScale
                    alpha = ringAlpha
                }
                .clip(CircleShape)
                .background(color),
        )
        Box(
            modifier = Modifier
                .size(7.5.dp)
                .clip(CircleShape)
                .background(color),
        )
    }
}

/** 底部弹窗里的通用行级按钮项（48dp 最小热区，清晰层次）。 */
@Composable
fun SheetActionButton(
    icon: ImageVector,
    label: String,
    tint: Color = LocalDaymarkSemantics.current.inkPrimary,
    containerColor: Color = LocalDaymarkSemantics.current.iconWell,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Surface(
        onClick = onClick,
        modifier = modifier.height(46.dp),
        shape = RoundedCornerShape(12.dp),
        color = containerColor,
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.Center,
        ) {
            Icon(icon, contentDescription = null, tint = tint, modifier = Modifier.size(18.dp))
            Spacer(modifier = Modifier.width(6.dp))
            Text(
                text = label,
                style = MaterialTheme.typography.labelLarge,
                color = tint,
                maxLines = 1,
            )
        }
    }
}

/** 统一底部弹层容器（24dp 圆角、清晰标题与关闭热区、键盘与导航栏自动避让）。 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun DaymarkSheetScaffold(
    title: String,
    subtitle: String? = null,
    onDismiss: () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        containerColor = sem.cardSurface,
        shape = RoundedCornerShape(topStart = 24.dp, topEnd = 24.dp),
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .navigationBarsPadding()
                .imePadding()
                .padding(horizontal = 20.dp)
                .padding(bottom = 18.dp),
        ) {
            if (title.isNotBlank()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(bottom = 14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = title,
                            style = MaterialTheme.typography.titleLarge,
                            color = sem.inkPrimary,
                        )
                        if (!subtitle.isNullOrBlank()) {
                            Text(
                                text = subtitle,
                                style = MaterialTheme.typography.bodySmall.copy(fontFeatureSettings = "tnum"),
                                color = sem.inkSecondary,
                                modifier = Modifier.padding(top = 2.dp),
                            )
                        }
                    }
                    Box(
                        modifier = Modifier
                            .size(32.dp)
                            .clip(CircleShape)
                            .background(sem.iconWell)
                            .clickable(onClick = onDismiss),
                        contentAlignment = Alignment.Center,
                    ) {
                        Icon(
                            Icons.Rounded.Close,
                            contentDescription = "关闭",
                            tint = sem.inkSecondary,
                            modifier = Modifier.size(16.dp),
                        )
                    }
                }
            }
            content()
        }
    }
}

/** 统一底部确认弹层（替代生硬 AlertDialog，用于移除电脑、锁屏、权限说明等关键操作）。 */
@Composable
fun DaymarkConfirmSheet(
    icon: ImageVector,
    title: String,
    message: String,
    confirmLabel: String,
    cancelLabel: String = "取消",
    destructive: Boolean = false,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    val haptic = LocalHapticFeedback.current
    val iconTint = if (destructive) sem.offlineRed else sem.inkPrimary
    val iconBg = if (destructive) sem.offlineRedSoft else sem.iconWell
    val btnBg = if (destructive) sem.offlineRed else sem.inkPrimary
    val btnFg = if (destructive) Color.White else MaterialTheme.colorScheme.background

    DaymarkSheetScaffold(
        title = "",
        onDismiss = onDismiss,
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Box(
                modifier = Modifier
                    .size(48.dp)
                    .clip(RoundedCornerShape(14.dp))
                    .background(iconBg),
                contentAlignment = Alignment.Center,
            ) {
                Icon(icon, contentDescription = null, tint = iconTint, modifier = Modifier.size(23.dp))
            }
            Spacer(modifier = Modifier.height(14.dp))
            Text(
                text = title,
                style = MaterialTheme.typography.titleLarge,
                color = sem.inkPrimary,
                textAlign = TextAlign.Center,
            )
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = message,
                style = MaterialTheme.typography.bodyMedium,
                color = sem.inkSecondary,
                textAlign = TextAlign.Center,
                modifier = Modifier.padding(horizontal = 8.dp),
            )
            Spacer(modifier = Modifier.height(22.dp))
            Button(
                onClick = {
                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                    onConfirm()
                },
                modifier = Modifier
                    .fillMaxWidth()
                    .height(48.dp),
                shape = RoundedCornerShape(13.dp),
                colors = ButtonDefaults.buttonColors(containerColor = btnBg, contentColor = btnFg),
            ) {
                Text(confirmLabel, style = MaterialTheme.typography.labelLarge)
            }
            Spacer(modifier = Modifier.height(8.dp))
            Surface(
                onClick = onDismiss,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(46.dp),
                shape = RoundedCornerShape(13.dp),
                color = sem.iconWell,
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text(cancelLabel, style = MaterialTheme.typography.labelLarge, color = sem.inkPrimary)
                }
            }
        }
    }
}

/** 极简 iOS / Orca 风格设置行：单色细线图标 + 单行标题 + 右侧状态值 + 箭头。 */
@Composable
fun SettingsListRow(
    icon: ImageVector,
    title: String,
    value: String? = null,
    valueColor: Color = LocalDaymarkSemantics.current.inkTertiary,
    leadingDotColor: Color? = null,
    showChevron: Boolean = true,
    tint: Color = LocalDaymarkSemantics.current.inkPrimary,
    onClick: (() -> Unit)? = null,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
            .padding(horizontal = 18.dp, vertical = 15.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (leadingDotColor != null) {
            Box(
                modifier = Modifier.size(22.dp),
                contentAlignment = Alignment.Center,
            ) {
                StatusDot(color = leadingDotColor)
            }
        } else {
            Icon(
                imageVector = icon,
                contentDescription = null,
                tint = tint,
                modifier = Modifier.size(21.dp),
            )
        }
        Spacer(modifier = Modifier.width(14.dp))
        Text(
            text = title,
            style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Normal),
            color = tint,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        if (!value.isNullOrBlank()) {
            Spacer(modifier = Modifier.width(8.dp))
            Text(
                text = value,
                style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum"),
                color = valueColor,
                maxLines = 1,
            )
        }
        if (showChevron) {
            Spacer(modifier = Modifier.width(4.dp))
            Icon(
                Icons.AutoMirrored.Rounded.KeyboardArrowRight,
                contentDescription = null,
                tint = sem.inkTertiary,
                modifier = Modifier.size(19.dp),
            )
        }
    }
}

/** 弹层内的单选勾选行（外观主题切换等）。 */
@Composable
fun SettingsCheckRow(
    title: String,
    subtitle: String? = null,
    selected: Boolean,
    onClick: () -> Unit,
) {
    val sem = LocalDaymarkSemantics.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyLarge.copy(
                    fontWeight = if (selected) FontWeight.Medium else FontWeight.Normal,
                ),
                color = sem.inkPrimary,
            )
            if (!subtitle.isNullOrBlank()) {
                Text(
                    text = subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = sem.inkSecondary,
                    modifier = Modifier.padding(top = 1.dp),
                )
            }
        }
        if (selected) {
            Icon(
                Icons.Rounded.Check,
                contentDescription = "已选中",
                tint = sem.linkBlue,
                modifier = Modifier.size(20.dp),
            )
        }
    }
}

data class SourceMeta(val label: String, val icon: ImageVector)

object Formatters {
    fun size(bytes: Long): String {
        if (bytes < 0L) return ""
        return when {
            bytes < 1024L -> "$bytes B"
            bytes < 1024L * 1024L -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
            bytes < 1024L * 1024L * 1024L -> String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0))
            else -> String.format(Locale.US, "%.2f GB", bytes / (1024.0 * 1024.0 * 1024.0))
        }
    }

    fun speed(bytesPerSec: Long): String {
        if (bytesPerSec <= 0L) return ""
        return "${size(bytesPerSec)}/s"
    }

    fun exactDateTime(epochMs: Long): String {
        if (epochMs <= 0L) return ""
        return SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.getDefault()).format(Date(epochMs))
    }

    fun shortDateTime(epochMs: Long): String = relativeTime(epochMs)

    /** 人性化相对时间（刚刚 / 5 分钟前 / 今天 15:50 / 昨天 21:14 / 1月2日）。 */
    fun relativeTime(epochMs: Long, nowMs: Long = System.currentTimeMillis()): String {
        if (epochMs <= 0L) return ""
        val diff = nowMs - epochMs
        if (diff in 0 until 60_000L) return "刚刚"
        if (diff in 60_000L until 3_600_000L) return "${diff / 60_000L} 分钟前"

        val calNow = Calendar.getInstance().apply { timeInMillis = nowMs }
        val calTarget = Calendar.getInstance().apply { timeInMillis = epochMs }
        val sameYear = calNow.get(Calendar.YEAR) == calTarget.get(Calendar.YEAR)
        val dayDiff = dayIndex(calNow) - dayIndex(calTarget)
        val hm = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date(epochMs))
        return when {
            dayDiff == 0 -> "今天 $hm"
            dayDiff == 1 -> "昨天 $hm"
            dayDiff == -1 -> "明天 $hm"
            sameYear -> SimpleDateFormat("M月d日", Locale.CHINA).format(Date(epochMs))
            else -> SimpleDateFormat("yyyy/M/d", Locale.CHINA).format(Date(epochMs))
        }
    }

    /** 收件箱日期分组桶：今天 / 昨天 / 更早。 */
    fun dateBucket(epochMs: Long, nowMs: Long = System.currentTimeMillis()): String {
        if (epochMs <= 0L) return "更早"
        val calNow = Calendar.getInstance().apply { timeInMillis = nowMs }
        val calTarget = Calendar.getInstance().apply { timeInMillis = epochMs }
        val dayDiff = dayIndex(calNow) - dayIndex(calTarget)
        return when {
            dayDiff <= 0 -> "今天"
            dayDiff == 1 -> "昨天"
            else -> "更早"
        }
    }

    private fun dayIndex(cal: Calendar): Int {
        return cal.get(Calendar.YEAR) * 366 + cal.get(Calendar.DAY_OF_YEAR)
    }

    fun todayHeading(): String =
        SimpleDateFormat("M月d日 EEEE", Locale.CHINA).format(Date())

    /** 去重标题与摘要（彻底避免重复显示，并把手机互传的本机裸路径转换为可读文件名列表）。 */
    fun distinctBody(title: String, body: String): String {
        val t = title.trim()
        val b = body.trim()
        if (b.isEmpty()) return ""
        val lines = b.lines().map { it.trim() }.filter { it.isNotEmpty() }
        val fileNames = lines.mapNotNull { line ->
            val clean = line.removePrefix("文件路径：").removePrefix("文件路径:").trim().trim('"', '\'')
            val isAbsPath = (clean.length >= 3 && clean[1] == ':' && (clean[2] == '\\' || clean[2] == '/')) ||
                (clean.startsWith("/") && !clean.startsWith("//"))
            if (isAbsPath) clean.substringAfterLast('\\').substringAfterLast('/').takeIf { it.isNotBlank() } else null
        }
        if (fileNames.isNotEmpty() && fileNames.size >= lines.count { !it.startsWith("目标工作台") && it != "文件路径：" }) {
            val wbLine = lines.firstOrNull { it.startsWith("目标工作台") }
            val filesLabel = if (fileNames.size == 1) {
                "文件：${fileNames[0]}"
            } else {
                "文件：${fileNames.take(3).joinToString("、")}${if (fileNames.size > 3) " 等 ${fileNames.size} 个" else ""}"
            }
            return if (!wbLine.isNullOrBlank()) "$wbLine · $filesLabel" else filesLabel
        }
        if (t.isEmpty()) return b
        if (b == t) return ""
        val normTitle = t.removeSuffix("…").removeSuffix("...").trim()
        if (normTitle.isNotEmpty() && b == normTitle) return ""
        if (b.startsWith(normTitle) && b.length <= normTitle.length + 2) return ""
        return b
    }

    /** 剥离列表摘要里的原始 Markdown 标记（##、-、**、` 等）。 */
    fun stripMarkdownSnippet(raw: String): String {
        return raw.lineSequence()
            .map { line ->
                line.trim()
                    .replace(Regex("""^#{1,6}\s+"""), "")
                    .replace(Regex("""^[-*+]\s+\[[ xX]\]\s+"""), "")
                    .replace(Regex("""^[-*+>]\s+"""), "")
                    .replace("**", "")
                    .replace("`", "")
                    .trim()
            }
            .filter { it.isNotEmpty() }
            .joinToString(" · ")
    }

    fun sourceMeta(source: String): SourceMeta {
        return when (source.lowercase(Locale.ROOT)) {
            "mshare", "share", "mobile", "app" -> SourceMeta("手机互传", Icons.Outlined.Smartphone)
            "clipboard", "clip" -> SourceMeta("剪贴板", Icons.Outlined.ContentPaste)
            "ocr", "screenshot" -> SourceMeta("截图识字", Icons.Outlined.DocumentScanner)
            "quick" -> SourceMeta("速记", Icons.Outlined.Bolt)
            "ssh" -> SourceMeta("SSH", Icons.Outlined.Terminal)
            "github", "trending" -> SourceMeta("GitHub", Icons.Outlined.Language)
            "auto", "ai" -> SourceMeta("自动捕获", Icons.Outlined.AutoAwesome)
            else -> SourceMeta("收件", Icons.Outlined.Inbox)
        }
    }

    fun fileExtLabel(name: String): String {
        val ext = name.substringAfterLast('.', "").uppercase(Locale.ROOT)
        return when {
            ext.isEmpty() -> "FILE"
            ext.length <= 4 -> ext
            else -> ext.take(4)
        }
    }
}
