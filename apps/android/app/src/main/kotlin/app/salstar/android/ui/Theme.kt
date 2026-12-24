package app.salstar.android.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

val Space = Color(0xFF05060F)
val Comet = Color(0xFFFFE08A)
val StarWhite = Color(0xFFF4F1E8)
val Dim = Color(0xFF9AA0B5)

private val colors = darkColorScheme(
    primary = Comet,
    onPrimary = Space,
    background = Space,
    onBackground = StarWhite,
    surface = Color(0xFF11131F),
    onSurface = StarWhite,
    surfaceVariant = Color(0xFF1B1E2E),
    onSurfaceVariant = Dim,
    error = Color(0xFFFF8A80),
)

/** 살별은 늘 밤하늘이라 어두운 색 하나만 씁니다. */
@Composable
fun SalStarTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = colors, content = content)
}
