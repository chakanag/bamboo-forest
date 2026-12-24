import SwiftUI
import SalStarCore

let contactEmail = "salstar.admin@gmail.com"
let maxLength = 200
let comet = Color(red: 1, green: 0.878, blue: 0.541)
let space = Color(red: 0.02, green: 0.024, blue: 0.059)
let dim = Color(red: 0.6, green: 0.63, blue: 0.71)

struct RootView: View {
    @Bindable var model: StarsModel
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.openURL) private var openURL
    @State private var inviteCode = ""
    @State private var composing = false
    @State private var showingSettings = false
    @State private var askingTerms = false
    /// 이용약관·운영정책에 동의한 판. 약관이 크게 바뀌면 termsVersion을 올려 다시 동의를 받습니다.
    @AppStorage("termsAcceptedVersion") private var termsAccepted = 0
    private let termsVersion = 1

    var body: some View {
        ZStack(alignment: .top) {
            UniverseView(stars: model.stars, now: model.now) { model.select($0) }
                .ignoresSafeArea()
            HStack {
                VStack(alignment: .leading, spacing: 2) {
                    Text("살별").font(.title2.bold()).foregroundStyle(comet)
                    Text("지금 떠 있는 별 \(model.stars.count)개").font(.caption).foregroundStyle(dim)
                }
                Spacer()
                Button("설정") { showingSettings = true; model.loadBlockSummary() }
            }
            .padding(.horizontal)
            if model.loading {
                ProgressView().frame(maxHeight: .infinity)
            } else if let error = model.error, model.stars.isEmpty {
                VStack(spacing: 12) {
                    Text(error).multilineTextAlignment(.center)
                    Button("다시 불러오기") { model.refresh() }.buttonStyle(.borderedProminent)
                }
                .padding().frame(maxHeight: .infinity)
            } else if model.stars.isEmpty {
                Text("아직 떠 있는 별이 없어요.\n첫 별을 띄워 보세요.")
                    .multilineTextAlignment(.center).foregroundStyle(dim).frame(maxHeight: .infinity)
            }
        }
        .overlay(alignment: .bottomTrailing) {
            Button { if termsAccepted >= termsVersion { composing = true } else { askingTerms = true } } label: { Label("별 띄우기", systemImage: "sparkles") }
                .buttonStyle(.borderedProminent).tint(comet).foregroundStyle(space)
                .padding(24)
        }
        .overlay(alignment: .bottom) {
            if let notice = model.notice {
                Text(notice)
                    .font(.callout).padding(12)
                    .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
                    .padding(.bottom, 90).padding(.horizontal)
                    .task(id: notice) {
                        try? await Task.sleep(nanoseconds: 3_000_000_000)
                        if model.notice == notice { model.notice = nil }
                    }
            }
        }
        .background(space)
        .task { model.refresh() }
        .onChange(of: scenePhase, initial: true) { _, phase in
            if phase == .active { model.startLive() } else { model.stopLive() }
        }
        .sheet(item: $model.selected) { live in
            StarSheet(model: model, live: live).presentationDetents([.medium, .large])
        }
        .sheet(isPresented: $composing) {
            ComposerView(busy: model.busy) { text in model.create(text) { composing = false } }
                .presentationDetents([.medium])
        }
        .sheet(isPresented: $showingSettings) { SettingsView(model: model) }
        // 처음 별을 띄우기 전에 약관·운영정책 동의를 받습니다 (App Store·Google Play 사용자 콘텐츠 정책).
        .alert("별을 띄우기 전에", isPresented: $askingTerms) {
            Button("이용약관 보기") { openURL(URL(string: "https://salstar.app/terms")!) }
            Button("개인정보처리방침 보기") { openURL(URL(string: "https://salstar.app/privacy")!) }
            Button("동의하고 계속") { termsAccepted = termsVersion; composing = true }
            Button("취소", role: .cancel) {}
        } message: {
            Text("살별에서는 괴롭힘, 혐오, 성적인 내용, 개인정보, 불법적인 내용을 올릴 수 없어요. 이런 별은 신고로 가려지고 운영자가 지워요. 계속하면 이용약관과 개인정보처리방침에 동의하는 거예요.")
        }
        .alert("초대 코드", isPresented: Binding(get: { model.invitePrompt != nil }, set: { if !$0 { model.dismissInvite() } })) {
            TextField("초대 코드", text: $inviteCode)
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
            Button("확인") { model.submitInvite(inviteCode); inviteCode = "" }
            Button("나중에", role: .cancel) { model.dismissInvite() }
        } message: {
            Text(model.invitePrompt ?? "")
        }
        .alert("혼자 견디지 않아도 돼요", isPresented: Binding(get: { model.support != nil }, set: { if !$0 { model.support = nil } })) {
            if let phone = model.support?.phone, let url = URL(string: "tel:\(phone)") {
                Button("\(phone) 전화하기") { openURL(url); model.support = nil }
            }
            Button("닫기", role: .cancel) { model.support = nil }
        } message: {
            Text(model.support?.message ?? "")
        }
    }
}


/// 우주 화면. 별은 웹·안드로이드와 같은 자리에 뜨고, 밝을수록 크고, 사라질 때가 가까울수록 흐려집니다.
struct UniverseView: View {
    let stars: [LiveStar]
    let now: Date
    let onTap: (LiveStar) -> Void

    var body: some View {
        GeometryReader { geo in
            let scale = Universe.worldScale(stars.count)
            let worldWidth = geo.size.width * scale
            ScrollView(.horizontal, showsIndicators: false) {
                ZStack(alignment: .topLeading) {
                    Canvas { ctx, size in
                        ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .linearGradient(
                            Gradient(colors: [space, Color(red: 0.04, green: 0.06, blue: 0.19), space]),
                            startPoint: .zero, endPoint: CGPoint(x: 0, y: size.height)))
                        for i in 0..<90 {
                            let r = Universe.seededRandom(Universe.hashString("dust\(i)"))
                            let p = CGPoint(x: r() * size.width, y: r() * size.height)
                            ctx.fill(Path(ellipseIn: CGRect(x: p.x - 1, y: p.y - 1, width: 2, height: 2)), with: .color(.white.opacity(0.18)))
                        }
                        let placed = stars.map { ($0, point($0, size)) }
                        let permanent = placed.filter { $0.0.isPermanent }
                        let byId = Dictionary(uniqueKeysWithValues: permanent.map { ($0.0.id, $0.1) })
                        for (a, b) in Universe.constellationEdges(permanent.map { ($0.0.id, Universe.Point(x: $0.1.x, y: $0.1.y)) }) {
                            guard let pa = byId[a], let pb = byId[b] else { continue }
                            var line = Path(); line.move(to: pa); line.addLine(to: pb)
                            ctx.stroke(line, with: .color(comet.opacity(0.25)), lineWidth: 1)
                        }
                        for (s, p) in placed {
                            let r = s.radius
                            let color = s.isPermanent ? comet : Color.white
                            let a = s.alpha(at: now)
                            ctx.fill(Path(ellipseIn: CGRect(x: p.x - r * 2.6, y: p.y - r * 2.6, width: r * 5.2, height: r * 5.2)), with: .color(color.opacity(a * 0.25)))
                            ctx.fill(Path(ellipseIn: CGRect(x: p.x - r, y: p.y - r, width: r * 2, height: r * 2)), with: .color(color.opacity(a)))
                        }
                    }
                    .frame(width: worldWidth, height: geo.size.height)
                    .contentShape(Rectangle())
                    .onTapGesture(coordinateSpace: .local) { tap in
                        let size = CGSize(width: worldWidth, height: geo.size.height)
                        let nearest = stars.map { ($0, point($0, size)) }
                            .min { hypot($0.1.x - tap.x, $0.1.y - tap.y) < hypot($1.1.x - tap.x, $1.1.y - tap.y) }
                        if let nearest, hypot(nearest.1.x - tap.x, nearest.1.y - tap.y) <= 28 { onTap(nearest.0) }
                    }
                    .accessibilityElement()
                    .accessibilityLabel("별 \(stars.count)개가 떠 있는 우주")
                    .accessibilityHint("별을 누르면 내용을 볼 수 있어요")
                }
            }
        }
    }

    private func point(_ s: LiveStar, _ size: CGSize) -> CGPoint {
        let p = Universe.position(s.star)
        return CGPoint(x: p.x * size.width, y: p.y * size.height)
    }
}
