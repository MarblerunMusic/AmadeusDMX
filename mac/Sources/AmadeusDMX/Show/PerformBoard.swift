// Perform Only: what the operator needs at a glance, big, instead of the 3D stage.
import AmadeusKit
import SwiftUI

/// Perform Only: what the operator needs at a glance, big, instead of the 3D stage.
struct PerformBoard: View {
    @Environment(AppModel.self) private var model
    @Environment(\.openWindow) private var openWindow
    @ObservedObject var stage: StageController
    @ObservedObject var os2l: Os2lController
    @State private var showOs2lSettings = false

    var body: some View {
        ZStack {
            Color(nsColor: .underPageBackgroundColor).ignoresSafeArea()
            VStack(spacing: 14) {
                if let h = model.feed.hello, model.showState.isActive, h.phrases.indices.contains(model.feed.phrase) {
                    let i = model.feed.phrase, d = h.phrases[i]
                    Text(d.section.uppercased())
                        .font(.system(size: 72, weight: .heavy, design: .rounded))
                        .foregroundStyle(Color(simd: Sections.color(d.section)))
                    IntensityPips(level: d.intensity).scaleEffect(1.6).padding(.bottom, 6)
                    if h.phrases.indices.contains(i + 1) {
                        let next = h.phrases[i + 1], left = max(0, next.start - model.feed.time)
                        Text("\(next.dropScore >= 0.6 || next.section == "drop" ? "⚡ " : "")\(next.section) in \(Int(left)) s")
                            .font(.title2.monospacedDigit()).foregroundStyle(.secondary)
                    }
                } else {
                    Image(systemName: model.mode.symbol).font(.system(size: 44)).foregroundStyle(.secondary)
                    Text(model.mode.title).font(.title.bold())
                    Text(model.mode.detail)
                        .foregroundStyle(.secondary)
                }
                if model.mode == .ledwall || model.wallOutput.settings.on {
                    Picker("LED Wall Scene", selection: $stage.wallScene) {
                        ForEach(WallScene.allCases) { scene in
                            Label(scene.title, systemImage: scene.symbol).tag(scene)
                        }
                    }
                    Toggle("Return to director at next phrase", isOn: $stage.wallAutoReturn)
                        .toggleStyle(.checkbox)
                    Toggle("Enable VirtualDJ OS2L control", isOn: $os2l.enabled)
                        .toggleStyle(.checkbox)
                        .help("Anyone on the local network can trigger LED wall scenes while enabled.")
                    Text(os2l.status).font(.caption).foregroundStyle(.secondary)
                    Button("OS2L connection settings…") { showOs2lSettings = true }
                }
                if model.mode == .ledwall {
                    Button("LED Wall Output…") { openWindow(id: "walloutput") }
                    if let problem = model.wallOutput.problem {
                        Text(problem).font(.callout).foregroundStyle(.orange)
                    }
                } else {
                    HStack(spacing: 8) {
                        Image(systemName: "cable.connector")
                        Text(model.currentSet.map { $0.isVirtual ? "No lights in this set (visualiser only)" : $0.outputText } ?? "No set")
                    }
                    .font(.callout).foregroundStyle(.secondary).padding(.top, 10)
                }
                Button("Show the Stage") { model.setMode(.both) }
                    .buttonStyle(.glass)
                    .help("Perform + Visualise: the 3D stage alongside the lights")
            }
            .padding(40)
            .sheet(isPresented: $showOs2lSettings) { Os2lSettingsView(os2l: os2l) }
        }
    }
}
