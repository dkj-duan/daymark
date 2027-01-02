package com.daymark.companion.ui.theme

import android.os.Build
import android.provider.Settings
import androidx.compose.animation.core.CubicBezierEasing
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.domain.model.AppThemeMode

/**
 * 极简温润 · iOS / Editorial 设计令牌：
 * - 所有正文与次要文本在浅/深双主题下均满足 WCAG AA (>= 4.5:1) 对比度；
 * - 浅色画布 #F6F6F3 + 纯白分组卡 #FFFFFF + 墨黑主色 #141416 + 克制功能蓝 #1D63ED；
 * - 深色画布 #0D0E11 + 炭黑分组卡 #16181D + 柔和纯白文字 #F2F3F5 + 亮蓝 #5C9EFF。
 */
@Immutable
data class DaymarkSemanticColors(
    val inkPrimary: Color,
    val inkSecondary: Color,
    val inkTertiary: Color,
    val linkBlue: Color,
    val linkBlueSoft: Color,
    val onlineGreen: Color,
    val onlineGreenSoft: Color,
    val offlineRed: Color,
    val offlineRedSoft: Color,
    val warnAmber: Color,
    val warnAmberSoft: Color,
    val iconWell: Color,
    val cardSurface: Color,
    val pillTrack: Color,
    val divider: Color,
    val subtleStroke: Color,
    val tabBarBg: Color,
    val tabActive: Color,
    val tabInactive: Color,
    val switchGreen: Color,
    val skeletonBase: Color,
    val skeletonHighlight: Color,
)

private val LightSemantic = DaymarkSemanticColors(
    inkPrimary = Color(0xFF141416),
    inkSecondary = Color(0xFF56565E),
    inkTertiary = Color(0xFF6B6B73),
    linkBlue = Color(0xFF1D63ED),
    linkBlueSoft = Color(0xFFEBF2FF),
    onlineGreen = Color(0xFF188038),
    onlineGreenSoft = Color(0xFFE7F5EC),
    offlineRed = Color(0xFFD93025),
    offlineRedSoft = Color(0xFFFDECEB),
    warnAmber = Color(0xFFB45309),
    warnAmberSoft = Color(0xFFFEF3E2),
    iconWell = Color(0xFFF1F1EE),
    cardSurface = Color(0xFFFFFFFF),
    pillTrack = Color(0xFFEAEAE6),
    divider = Color(0xFFE8E8E3),
    subtleStroke = Color(0xFFE3E3DE),
    tabBarBg = Color(0xFFFFFFFF),
    tabActive = Color(0xFF141416),
    tabInactive = Color(0xFF6E6E76),
    switchGreen = Color(0xFF34C759),
    skeletonBase = Color(0xFFE7E7E2),
    skeletonHighlight = Color(0xFFFFFFFF),
)

private val DarkSemantic = DaymarkSemanticColors(
    inkPrimary = Color(0xFFF2F3F5),
    inkSecondary = Color(0xFFAEB2BC),
    inkTertiary = Color(0xFF8C919C),
    linkBlue = Color(0xFF64A2FF),
    linkBlueSoft = Color(0xFF182842),
    onlineGreen = Color(0xFF34D399),
    onlineGreenSoft = Color(0xFF123026),
    offlineRed = Color(0xFFF87171),
    offlineRedSoft = Color(0xFF381A1B),
    warnAmber = Color(0xFFFBBF24),
    warnAmberSoft = Color(0xFF33260F),
    iconWell = Color(0xFF21242C),
    cardSurface = Color(0xFF16181D),
    pillTrack = Color(0xFF20232B),
    divider = Color(0xFF252832),
    subtleStroke = Color(0xFF282C36),
    tabBarBg = Color(0xFF111318),
    tabActive = Color(0xFFFFFFFF),
    tabInactive = Color(0xFF8B909B),
    switchGreen = Color(0xFF30D158),
    skeletonBase = Color(0xFF1F222A),
    skeletonHighlight = Color(0xFF353A47),
)

val LocalDaymarkSemantics = staticCompositionLocalOf { LightSemantic }
val LocalReducedMotion = staticCompositionLocalOf { false }

object DaymarkMotion {
    val EaseOut = CubicBezierEasing(0.23f, 1f, 0.32f, 1f)
    const val PRESS_MS = 120
    const val STATE_MS = 190
    const val SHEET_MS = 240
}

private val LightColorScheme = lightColorScheme(
    primary = Color(0xFF141416),
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = Color(0xFFEBEBE7),
    onPrimaryContainer = Color(0xFF141416),
    secondary = Color(0xFF1D63ED),
    onSecondary = Color(0xFFFFFFFF),
    secondaryContainer = Color(0xFFEBF2FF),
    onSecondaryContainer = Color(0xFF103A94),
    tertiary = Color(0xFF188038),
    onTertiary = Color(0xFFFFFFFF),
    background = Color(0xFFF6F6F3),
    onBackground = Color(0xFF141416),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF141416),
    surfaceVariant = Color(0xFFEFEFEB),
    onSurfaceVariant = Color(0xFF56565E),
    surfaceContainerLowest = Color(0xFFFFFFFF),
    surfaceContainerLow = Color(0xFFFCFCFA),
    surfaceContainer = Color(0xFFF1F1EE),
    surfaceContainerHigh = Color(0xFFEAEAE6),
    surfaceContainerHighest = Color(0xFFE2E2DD),
    outline = Color(0xFFCFCFCA),
    outlineVariant = Color(0xFFE8E8E3),
    error = Color(0xFFD93025),
    onError = Color(0xFFFFFFFF),
    errorContainer = Color(0xFFFDECEB),
    onErrorContainer = Color(0xFF8C1D18),
)

private val DarkColorScheme = darkColorScheme(
    primary = Color(0xFFF2F3F5),
    onPrimary = Color(0xFF111318),
    primaryContainer = Color(0xFF262A34),
    onPrimaryContainer = Color(0xFFF2F3F5),
    secondary = Color(0xFF64A2FF),
    onSecondary = Color(0xFF0A1F44),
    secondaryContainer = Color(0xFF182842),
    onSecondaryContainer = Color(0xFFD6E6FF),
    tertiary = Color(0xFF34D399),
    onTertiary = Color(0xFF063322),
    background = Color(0xFF0D0E11),
    onBackground = Color(0xFFF2F3F5),
    surface = Color(0xFF16181D),
    onSurface = Color(0xFFF2F3F5),
    surfaceVariant = Color(0xFF21242C),
    onSurfaceVariant = Color(0xFFAEB2BC),
    surfaceContainerLowest = Color(0xFF0A0B0E),
    surfaceContainerLow = Color(0xFF14161B),
    surfaceContainer = Color(0xFF1C1F26),
    surfaceContainerHigh = Color(0xFF242831),
    surfaceContainerHighest = Color(0xFF2D313D),
    outline = Color(0xFF3C404C),
    outlineVariant = Color(0xFF252832),
    error = Color(0xFFF87171),
    onError = Color(0xFF450A0A),
    errorContainer = Color(0xFF381A1B),
    onErrorContainer = Color(0xFFFECACA),
)

private val DaymarkTypography = Typography(
    headlineLarge = TextStyle(fontSize = 27.sp, lineHeight = 33.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.4).sp),
    headlineMedium = TextStyle(fontSize = 22.sp, lineHeight = 28.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.3).sp),
    headlineSmall = TextStyle(fontSize = 19.sp, lineHeight = 25.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.2).sp),
    titleLarge = TextStyle(fontSize = 17.sp, lineHeight = 23.sp, fontWeight = FontWeight.SemiBold, letterSpacing = (-0.15).sp),
    titleMedium = TextStyle(fontSize = 15.5.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold),
    titleSmall = TextStyle(fontSize = 14.5.sp, lineHeight = 20.sp, fontWeight = FontWeight.Medium),
    bodyLarge = TextStyle(fontSize = 15.sp, lineHeight = 22.sp, fontWeight = FontWeight.Normal),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.Normal),
    bodySmall = TextStyle(fontSize = 12.5.sp, lineHeight = 18.sp, fontWeight = FontWeight.Normal),
    labelLarge = TextStyle(fontSize = 13.5.sp, lineHeight = 18.sp, fontWeight = FontWeight.Medium),
    labelMedium = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium),
    labelSmall = TextStyle(fontSize = 11.sp, lineHeight = 14.sp, fontWeight = FontWeight.Medium),
)

private val DaymarkShapes = Shapes(
    small = RoundedCornerShape(10.dp),
    medium = RoundedCornerShape(14.dp),
    large = RoundedCornerShape(18.dp),
    extraLarge = RoundedCornerShape(24.dp),
)

@Composable
fun DaymarkTheme(
    themeMode: AppThemeMode = AppThemeMode.SYSTEM,
    useDynamicColor: Boolean = false,
    content: @Composable () -> Unit,
) {
    val context = LocalContext.current
    val dark = when (themeMode) {
        AppThemeMode.LIGHT -> false
        AppThemeMode.DARK -> true
        AppThemeMode.SYSTEM -> isSystemInDarkTheme()
    }
    val colorScheme = when {
        useDynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        }
        dark -> DarkColorScheme
        else -> LightColorScheme
    }
    val semantics = if (dark) DarkSemantic else LightSemantic
    val reducedMotion = remember(context) {
        runCatching {
            Settings.Global.getFloat(context.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) == 0f
        }.getOrDefault(false)
    }

    CompositionLocalProvider(
        LocalDaymarkSemantics provides semantics,
        LocalReducedMotion provides reducedMotion,
    ) {
        MaterialTheme(
            colorScheme = colorScheme,
            typography = DaymarkTypography,
            shapes = DaymarkShapes,
            content = content,
        )
    }
}
