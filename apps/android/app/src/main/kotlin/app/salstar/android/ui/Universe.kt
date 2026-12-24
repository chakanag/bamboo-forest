package app.salstar.android.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import app.salstar.core.LiveStar
import app.salstar.core.Universe
import kotlin.math.hypot

/**
 * 우주 화면. 별은 웹과 같은 자리에 뜨고, 밝을수록 크고, 사라질 때가 가까울수록 흐려집니다.
 * 영원히 남는 별끼리는 별자리 선으로 잇습니다. 별이 많아지면 우주가 넓어져 옆으로 끌어 둘러봅니다.
 */
@Composable
fun UniverseCanvas(
    stars: List<LiveStar>,
    nowMillis: Long,
    onTap: (LiveStar) -> Unit,
    modifier: Modifier = Modifier,
) {
    val density = LocalDensity.current
    var scrollX by remember { mutableFloatStateOf(0f) }
    val scale = Universe.worldScale(stars.size).toFloat()
    val dust = remember { List(90) { i -> Universe.seededRandom(Universe.hashString("dust$i")).let { r -> Offset(r().toFloat(), r().toFloat()) } } }

    fun layout(width: Float, height: Float): List<Pair<LiveStar, Offset>> {
        val worldWidth = width * scale
        return stars.map { s ->
            val p = Universe.position(s.star)
            s to Offset((p.x * worldWidth).toFloat() - scrollX, (p.y * height).toFloat())
        }
    }

    Canvas(
        modifier = modifier
            .fillMaxSize()
            .semantics { contentDescription = "별 ${stars.size}개가 떠 있는 우주. 별을 누르면 내용을 볼 수 있어요." }
            .pointerInput(scale) {
                detectHorizontalDragGestures { _, drag ->
                    val max = size.width * (scale - 1f)
                    scrollX = (scrollX - drag).coerceIn(0f, max.coerceAtLeast(0f))
                }
            }
            .pointerInput(stars, scale) {
                detectTapGestures { tap ->
                    val hitRadius = 24.dp.toPx()
                    layout(size.width.toFloat(), size.height.toFloat())
                        .minByOrNull { (_, o) -> hypot(o.x - tap.x, o.y - tap.y) }
                        ?.takeIf { (_, o) -> hypot(o.x - tap.x, o.y - tap.y) <= hitRadius }
                        ?.let { onTap(it.first) }
                }
            },
    ) {
        drawRect(Brush.verticalGradient(listOf(Space, Color(0xFF0B1030), Space)))
        for (d in dust) {
            drawCircle(Color.White.copy(alpha = 0.18f), radius = 1.2f, center = Offset(d.x * size.width, d.y * size.height))
        }
        val placed = layout(size.width, size.height)
        val permanent = placed.filter { it.first.isPermanent }
        val byId = permanent.associate { it.first.id to it.second }
        val edges = Universe.constellationEdges(permanent.map { (s, o) -> s.id to Universe.Point(o.x.toDouble(), o.y.toDouble()) })
        for ((a, b) in edges) {
            val pa = byId[a] ?: continue
            val pb = byId[b] ?: continue
            drawLine(Comet.copy(alpha = 0.25f), pa, pb, strokeWidth = 1.5f)
        }
        for ((s, o) in placed) {
            val r = (s.radius * density.density).toFloat()
            val alpha = s.alpha(nowMillis).toFloat()
            val color = if (s.isPermanent) Comet else StarWhite
            drawCircle(color.copy(alpha = alpha * 0.25f), radius = r * 2.6f, center = o)
            drawCircle(color.copy(alpha = alpha), radius = r, center = o)
        }
    }
}
