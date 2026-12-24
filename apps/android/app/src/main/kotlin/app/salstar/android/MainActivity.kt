package app.salstar.android

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import app.salstar.android.ui.SalStarRoot
import app.salstar.android.ui.SalStarTheme
import app.salstar.android.ui.StarsViewModel
import app.salstar.core.StarLinks

class MainActivity : ComponentActivity() {
    private val viewModel: StarsViewModel by viewModels { StarsViewModel.factory(application as SalStarApplication) }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge()
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) openLink(intent)
        setContent {
            SalStarTheme { SalStarRoot(viewModel) }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        openLink(intent)
    }

    /** 공유 링크로 열렸으면 그 별을 띄웁니다. */
    private fun openLink(intent: Intent?) {
        if (intent?.action != Intent.ACTION_VIEW) return
        StarLinks.parse(intent.dataString)?.let { viewModel.openStar(it) }
    }
}
