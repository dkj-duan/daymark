package com.daymark.companion.ui.startup

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.daymark.companion.R
import com.daymark.companion.ui.theme.DaymarkMotion
import com.daymark.companion.ui.theme.LocalReducedMotion
import kotlinx.coroutines.delay

private const val INTRO_ENTER_MS = 130
private const val INTRO_REVEAL_MS = 380L
private const val INTRO_EXIT_MS = 120

@Composable
internal fun FirstLaunchIntro(content: @Composable () -> Unit) {
    val reducedMotion = LocalReducedMotion.current
    var showIntro by rememberSaveable { mutableStateOf(true) }

    LaunchedEffect(Unit) {
        if (!reducedMotion) delay(INTRO_REVEAL_MS)
        showIntro = false
    }

    Box(Modifier.fillMaxSize()) {
        if (!showIntro || reducedMotion) content()
        AnimatedVisibility(
            visible = showIntro && !reducedMotion,
            enter = EnterTransition.None,
            exit = fadeOut(tween(INTRO_EXIT_MS)),
        ) {
            LaunchBrand()
        }
    }
}

@Composable
private fun LaunchBrand() {
    val colors = MaterialTheme.colorScheme
    val appearance = remember { Animatable(0f) }
    LaunchedEffect(Unit) {
        appearance.animateTo(1f, tween(INTRO_ENTER_MS, easing = DaymarkMotion.EaseOut))
    }

    Box(
        modifier = Modifier.fillMaxSize().background(colors.background).safeDrawingPadding(),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier.padding(horizontal = 24.dp).graphicsLayer {
                alpha = appearance.value
                val scale = 0.97f + 0.03f * appearance.value
                scaleX = scale
                scaleY = scale
            },
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Box(
                modifier = Modifier.size(92.dp).background(colors.secondaryContainer, CircleShape),
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painter = painterResource(R.drawable.daymark_brand_icon),
                    contentDescription = null,
                    modifier = Modifier.size(66.dp),
                )
            }
            Spacer(Modifier.height(18.dp))
            Text(
                text = "日迹伴侣",
                color = colors.onBackground,
                style = MaterialTheme.typography.headlineMedium,
                textAlign = TextAlign.Center,
            )
            Spacer(Modifier.height(4.dp))
            Text(
                text = "DAYMARK",
                color = colors.onSurfaceVariant,
                style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 2.4.sp),
                textAlign = TextAlign.Center,
            )
        }
    }
}
