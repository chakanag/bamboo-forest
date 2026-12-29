import SwiftUI
import SalStarCore

struct StarSheet: View {
    var model: StarsModel
    let live: LiveStar
    @State private var confirmReport = false
    @State private var confirmBlock = false

    var body: some View {
        let star = live.star
        VStack(alignment: .leading, spacing: 12) {
            if star.status == .blinded {
                Text("신고가 많아 가려진 별이에요.").foregroundStyle(dim)
            } else {
                Text(star.content).font(.body).textSelection(.enabled)
            }
            Text("\(formatRemaining(live.remainingSeconds(at: model.now))) · 조회 \(star.views) · 공감 \(star.recommendations)" + (star.planets > 0 ? " · 이야기 \(star.planets)" : ""))
                .font(.caption).foregroundStyle(dim)
            if !star.tags.isEmpty {
                Text(star.tags.map { "#\($0)" }.joined(separator: " ")).font(.caption).foregroundStyle(dim)
            }
            HStack {
                Button("공감") { model.recommend(star) }
                    .buttonStyle(.borderedProminent).tint(comet).foregroundStyle(space)
                    .disabled(model.busy || star.status == .blinded)
                ShareLink("공유", item: StarLinks.starURL(star.id)).buttonStyle(.bordered)
            }
            Divider()
            HStack {
                Button("신고하기") { confirmReport = true }.disabled(model.busy)
                Button("이 글 안 보기") { confirmBlock = true }.disabled(model.busy)
            }
            .font(.callout)
            Spacer(minLength: 0)
        }
        .padding(24)
        .confirmationDialog("이 별을 신고할까요?", isPresented: $confirmReport, titleVisibility: .visible) {
            Button("신고", role: .destructive) { model.report(star) }
        } message: {
            Text("괴롭힘, 혐오, 개인정보, 불법적인 내용이면 신고해 주세요. 신고가 쌓이면 별이 가려지고 운영자가 살펴봐요.")
        }
        .confirmationDialog("이 별을 안 볼까요?", isPresented: $confirmBlock, titleVisibility: .visible) {
            Button("안 보기", role: .destructive) { model.block(star) }
        } message: {
            Text("이 별이 내 우주에서 사라져요. 상대에게는 알리지 않고, 설정에서 언제든 다시 볼 수 있어요. 괴롭히는 글이면 신고도 해 주세요. 운영자가 쓴 사람의 글쓰기를 멈출 수 있어요.")
        }
    }
}

struct ComposerView: View {
    let busy: Bool
    let onSubmit: (String) -> Void
    @State private var text = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("새 별 띄우기").font(.headline)
            Text("별은 10분 동안 떠 있어요. 공감을 받으면 오래 남고, 아주 많이 받으면 영원히 남아요.")
                .font(.caption).foregroundStyle(dim)
            TextEditor(text: $text)
                .frame(minHeight: 120)
                .scrollContentBackground(.hidden)
                .padding(8)
                .background(Color.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 10))
                .onChange(of: text) { _, value in if value.count > maxLength { text = String(value.prefix(maxLength)) } }
            Text("\(text.count)/\(maxLength) · 전화번호 같은 개인정보는 올릴 수 없어요").font(.caption).foregroundStyle(dim)
            Button(busy ? "띄우는 중…" : "띄우기") { onSubmit(text) }
                .buttonStyle(.borderedProminent).tint(comet).foregroundStyle(space)
                .frame(maxWidth: .infinity)
                .disabled(busy || text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }
        .padding(24)
    }
}

struct SettingsView: View {
    var model: StarsModel
    @State private var confirmReset = false

    var body: some View {
        NavigationStack {
            List {
                Section("숨긴 글") {
                    Text("숨긴 글 \(model.blockedCount.map(String.init) ?? "…")개")
                    Button("숨긴 글 모두 다시 보기") { model.clearBlocks() }
                        .disabled(model.busy || (model.blockedCount ?? 0) == 0)
                }
                Section {
                    Button("익명 ID 새로 시작하기", role: .destructive) { confirmReset = true }
                } footer: {
                    Text("살별은 가입 없이 기기마다 익명 ID 하나로 써요.")
                }
                Section("안내") {
                    Link("이용약관", destination: URL(string: "https://salstar.app/terms")!)
                    Link("개인정보처리방침", destination: URL(string: "https://salstar.app/privacy")!)
                    Link("문의하기 (\(contactEmail))", destination: URL(string: "mailto:\(contactEmail)")!)
                }
            }
            .navigationTitle("설정")
            .confirmationDialog("익명 ID를 새로 시작할까요?", isPresented: $confirmReset, titleVisibility: .visible) {
                Button("새로 시작", role: .destructive) { model.resetIdentity() }
            } message: {
                Text("이 기기에서 쓴 별, 공감, 숨긴 글 기록과 더는 이어지지 않아요. 이미 띄운 별은 수명이 다하면 사라져요.")
            }
        }
    }
}
