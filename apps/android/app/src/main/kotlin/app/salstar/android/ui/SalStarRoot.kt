package app.salstar.android.ui

import android.content.Intent
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.salstar.core.LiveStar
import app.salstar.core.StarLinks
import app.salstar.core.StarStatus
import app.salstar.core.formatRemaining

const val CONTACT_EMAIL = "salstar.admin@gmail.com"
const val MAX_LENGTH = 200
private const val TERMS_URL = "https://salstar.app/terms"
private const val PRIVACY_URL = "https://salstar.app/privacy"

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SalStarRoot(vm: StarsViewModel) {
    val state by vm.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }
    var composing by rememberSaveable { mutableStateOf(false) }
    var settings by rememberSaveable { mutableStateOf(false) }

    LifecycleResumeEffect(Unit) {
        vm.startLive()
        onPauseOrDispose { vm.stopLive() }
    }
    LaunchedEffect(state.notice) {
        state.notice?.let { snackbar.showSnackbar(it); vm.dismissNotice() }
    }

    Scaffold(
        containerColor = Space,
        snackbarHost = { SnackbarHost(snackbar) },
        floatingActionButton = {
            ExtendedFloatingActionButton(onClick = { composing = true }) { Text("별 띄우기") }
        },
    ) { padding ->
        Box(Modifier.fillMaxSize()) {
            UniverseCanvas(state.stars, state.nowMillis, onTap = vm::select)
            Row(
                Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 16.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(Modifier.weight(1f)) {
                    Text("살별", style = MaterialTheme.typography.titleLarge, color = Comet)
                    Text("지금 떠 있는 별 ${state.stars.size}개", style = MaterialTheme.typography.bodySmall, color = Dim)
                }
                TextButton(onClick = { settings = true; vm.loadBlockSummary() }) { Text("설정") }
            }
            when {
                state.loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                state.error != null && state.stars.isEmpty() -> Column(
                    Modifier.align(Alignment.Center).padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text(state.error ?: "", color = StarWhite)
                    Spacer(Modifier.height(12.dp))
                    Button(onClick = vm::refresh) { Text("다시 불러오기") }
                }
                state.stars.isEmpty() -> Text(
                    "아직 떠 있는 별이 없어요.\n첫 별을 띄워 보세요.",
                    Modifier.align(Alignment.Center).padding(padding),
                    color = Dim,
                )
            }
        }
    }

    state.selected?.let { live ->
        ModalBottomSheet(onDismissRequest = vm::closeStar) {
            StarSheet(live, state.nowMillis, state.busy, vm)
        }
    }
    if (composing && !state.termsAccepted) {
        TermsDialog(onAccept = vm::acceptTerms, onDismiss = { composing = false })
    } else if (composing) {
        ModalBottomSheet(onDismissRequest = { composing = false }) {
            Composer(state.busy) { text -> vm.create(text) { composing = false } }
        }
    }
    if (settings) {
        ModalBottomSheet(onDismissRequest = { settings = false }) {
            SettingsSheet(state.blockedCount, state.busy, vm)
        }
    }
    state.invitePrompt?.let { InviteDialog(it, vm::submitInvite, vm::dismissInvite) }
    state.support?.let { support ->
        val context = LocalContext.current
        AlertDialog(
            onDismissRequest = vm::dismissSupport,
            title = { Text("혼자 견디지 않아도 돼요") },
            text = { Text(support.message) },
            confirmButton = {
                TextButton(onClick = {
                    context.startActivity(Intent(Intent.ACTION_DIAL, Uri.parse("tel:${support.phone}")))
                    vm.dismissSupport()
                }) { Text("${support.phone} 전화하기") }
            },
            dismissButton = { TextButton(onClick = vm::dismissSupport) { Text("닫기") } },
        )
    }
}

@Composable
private fun StarSheet(live: LiveStar, now: Long, busy: Boolean, vm: StarsViewModel) {
    val star = live.star
    val context = LocalContext.current
    var confirm by remember { mutableStateOf<String?>(null) }
    Column(Modifier.padding(horizontal = 24.dp).padding(bottom = 24.dp).navigationBarsPadding()) {
        if (star.status == StarStatus.BLINDED) {
            Text("신고가 많아 가려진 별이에요.", color = Dim)
        } else {
            Text(star.content, style = MaterialTheme.typography.bodyLarge)
        }
        Spacer(Modifier.height(12.dp))
        Text(
            "${formatRemaining(live.remainingSeconds(now))} · 조회 ${star.views} · 공감 ${star.recommendations}" +
                if (star.planets > 0) " · 이야기 ${star.planets}" else "",
            style = MaterialTheme.typography.bodySmall,
            color = Dim,
        )
        if (star.tags.isNotEmpty()) {
            Text(star.tags.joinToString(" ") { "#$it" }, style = MaterialTheme.typography.bodySmall, color = Dim)
        }
        Spacer(Modifier.height(16.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = !busy && star.status != StarStatus.BLINDED, onClick = { vm.recommend(star) }) { Text("공감") }
            OutlinedButton(onClick = {
                val send = Intent(Intent.ACTION_SEND).apply {
                    type = "text/plain"
                    putExtra(Intent.EXTRA_TEXT, StarLinks.starUrl(star.id))
                }
                context.startActivity(Intent.createChooser(send, "별 공유하기"))
            }) { Text("공유") }
        }
        Spacer(Modifier.height(8.dp))
        HorizontalDivider()
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton(enabled = !busy, onClick = { confirm = "report" }) { Text("신고하기") }
            TextButton(enabled = !busy, onClick = { confirm = "block" }) { Text("이 글 안 보기") }
        }
    }
    when (confirm) {
        "report" -> AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text("이 별을 신고할까요?") },
            text = { Text("괴롭힘, 혐오, 개인정보, 불법적인 내용이면 신고해 주세요. 신고가 쌓이면 별이 가려지고 운영자가 살펴봐요.") },
            confirmButton = { TextButton(onClick = { confirm = null; vm.report(star) }) { Text("신고") } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("취소") } },
        )
        "block" -> AlertDialog(
            onDismissRequest = { confirm = null },
            title = { Text("이 별을 안 볼까요?") },
            text = { Text("이 별이 내 우주에서 사라져요. 상대에게는 알리지 않고, 설정에서 언제든 다시 볼 수 있어요. 괴롭히는 글이면 신고도 해 주세요. 운영자가 쓴 사람의 글쓰기를 멈출 수 있어요.") },
            confirmButton = { TextButton(onClick = { confirm = null; vm.block(star) }) { Text("안 보기") } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("취소") } },
        )
    }
}

@Composable
private fun Composer(busy: Boolean, onSubmit: (String) -> Unit) {
    var text by rememberSaveable { mutableStateOf("") }
    Column(Modifier.padding(horizontal = 24.dp).padding(bottom = 24.dp).navigationBarsPadding()) {
        Text("새 별 띄우기", style = MaterialTheme.typography.titleMedium)
        Text("별은 10분 동안 떠 있어요. 공감을 받으면 오래 남고, 아주 많이 받으면 영원히 남아요.", style = MaterialTheme.typography.bodySmall, color = Dim)
        Spacer(Modifier.height(12.dp))
        OutlinedTextField(
            value = text,
            onValueChange = { text = it.take(MAX_LENGTH) },
            modifier = Modifier.fillMaxWidth().heightIn(min = 120.dp),
            placeholder = { Text("지금 떠오르는 생각을 적어 보세요") },
            supportingText = { Text("${text.length}/$MAX_LENGTH · 전화번호 같은 개인정보는 올릴 수 없어요") },
        )
        Spacer(Modifier.height(8.dp))
        Button(
            enabled = !busy && text.isNotBlank(),
            onClick = { onSubmit(text) },
            modifier = Modifier.fillMaxWidth(),
        ) { Text(if (busy) "띄우는 중…" else "띄우기") }
    }
}

@Composable
private fun SettingsSheet(blockedCount: Int?, busy: Boolean, vm: StarsViewModel) {
    val context = LocalContext.current
    var confirmReset by remember { mutableStateOf(false) }
    fun open(url: String) = CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(url))
    Column(
        Modifier.padding(horizontal = 24.dp).padding(bottom = 24.dp).navigationBarsPadding().verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text("설정", style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        Text("숨긴 글 ${blockedCount ?: "…"}개", style = MaterialTheme.typography.bodyMedium)
        TextButton(enabled = !busy && (blockedCount ?: 0) > 0, onClick = vm::clearBlocks) { Text("숨긴 글 모두 다시 보기") }
        HorizontalDivider()
        Text("살별은 가입 없이 기기마다 익명 ID 하나로 써요.", style = MaterialTheme.typography.bodySmall, color = Dim)
        TextButton(onClick = { confirmReset = true }) { Text("익명 ID 새로 시작하기") }
        HorizontalDivider()
        TextButton(onClick = { open(TERMS_URL) }) { Text("이용약관") }
        TextButton(onClick = { open(PRIVACY_URL) }) { Text("개인정보처리방침") }
        TextButton(onClick = {
            context.startActivity(Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:$CONTACT_EMAIL")))
        }) { Text("문의하기 ($CONTACT_EMAIL)") }
    }
    if (confirmReset) {
        AlertDialog(
            onDismissRequest = { confirmReset = false },
            title = { Text("익명 ID를 새로 시작할까요?") },
            text = { Text("이 기기에서 쓴 별, 공감, 숨긴 글 기록과 더는 이어지지 않아요. 이미 띄운 별은 수명이 다하면 사라져요.") },
            confirmButton = { TextButton(onClick = { confirmReset = false; vm.resetIdentity() }) { Text("새로 시작") } },
            dismissButton = { TextButton(onClick = { confirmReset = false }) { Text("취소") } },
        )
    }
}

/** 처음 별을 띄우기 전에 약관·운영정책 동의를 받습니다 (Google Play·App Store 사용자 콘텐츠 정책). */
@Composable
private fun TermsDialog(onAccept: () -> Unit, onDismiss: () -> Unit) {
    val context = LocalContext.current
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("별을 띄우기 전에") },
        text = {
            Column {
                Text(
                    "살별에서는 괴롭힘, 혐오, 성적인 내용, 개인정보, 불법적인 내용을 올릴 수 없어요. " +
                        "이런 별은 신고로 가려지고 운영자가 지워요. 계속하면 이용약관과 개인정보처리방침에 동의하는 거예요.",
                )
                TextButton(onClick = { CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(TERMS_URL)) }) { Text("이용약관 보기") }
                TextButton(onClick = { CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(PRIVACY_URL)) }) { Text("개인정보처리방침 보기") }
            }
        },
        confirmButton = { TextButton(onClick = onAccept) { Text("동의하고 계속") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("취소") } },
    )
}

@Composable
private fun InviteDialog(message: String, onSubmit: (String) -> Unit, onDismiss: () -> Unit) {
    var code by rememberSaveable { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("초대 코드") },
        text = {
            Column {
                Text(message)
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(value = code, onValueChange = { code = it.trim().take(64) }, singleLine = true)
            }
        },
        confirmButton = { TextButton(enabled = code.isNotBlank(), onClick = { onSubmit(code) }) { Text("확인") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("나중에") } },
    )
}
