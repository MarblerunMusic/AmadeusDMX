// The song on a timeline: time, the labelled sections and the waveform with its beatgrid.
import AmadeusKit
import AppKit
import SwiftUI

struct SongTimelineView: View {
    let editor: SongEditorModel
    var rename: () -> Void

    @Environment(AppModel.self) private var model
    @State private var scroll = ScrollPosition()
    @State private var offset: CGFloat = 0
    @State private var hover = CGPoint.zero
    @State private var hovering = false
    @State private var drag: Drag?
    @State private var wheelMonitor: Any?

    init(editor: SongEditorModel, rename: @escaping () -> Void) {
        self.editor = editor
        self.rename = rename
    }

    private enum Drag: Equatable {
        case boundary(left: Int, time: Double?)
        case section(Int?)
        case seek
    }

    static let height: CGFloat = 190
    static let strip: ClosedRange<CGFloat> = 28...62
    static let wave: ClosedRange<CGFloat> = 70...182
    private static let tile: CGFloat = 1024

    static func clock(_ time: Double) -> String {
        let seconds = Int(max(0, time))
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }

    var body: some View {
        GeometryReader { geo in
            let width = max(1, geo.size.width * editor.zoom)
            ScrollView(.horizontal) {
                content(width)
            }
            .scrollPosition($scroll)
            .onScrollGeometryChange(for: CGFloat.self) { $0.contentOffset.x } action: { _, x in offset = x }
            .onScrollPhaseChange { _, phase in
                if phase == .interacting { editor.follow = false }   // you scrolled: stay there
            }
            .onChange(of: editor.position) { _, _ in follow(width, geo.size.width, requested: false) }
            .onChange(of: editor.seeks) { _, _ in follow(width, geo.size.width, requested: true) }
        }
        .frame(height: Self.height)
        .background(Color.black.opacity(0.85), in: RoundedRectangle(cornerRadius: 6))
        .onAppear(perform: watchWheel)
        .onDisappear {
            if let wheelMonitor { NSEvent.removeMonitor(wheelMonitor) }
            wheelMonitor = nil
        }
    }

    private func follow(_ content: CGFloat, _ viewport: CGFloat, requested: Bool) {
        guard editor.duration > 0 else { return }
        let x = TimelineFollow.offset(position: editor.position / editor.duration, content: content, viewport: viewport,
                                      current: offset, enabled: editor.follow, atEnd: editor.atEnd,
                                      moving: editor.playing || requested)
        if abs(x - offset) > 0.5 { scroll.scrollTo(x: x) }
    }

    /// ⌘ + scroll zooms.
    private func watchWheel() {
        wheelMonitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { event in
            guard event.modifierFlags.contains(.command) else { return event }
            let delta = event.scrollingDeltaY
            let used = MainActor.assumeIsolated { () -> Bool in
                guard hovering else { return false }
                let zooms = SongEditorModel.zooms
                if delta != 0, let i = zooms.firstIndex(of: editor.zoom) {
                    editor.zoom = zooms[min(max(0, i + (delta > 0 ? 1 : -1)), zooms.count - 1)]
                }
                return true
            }
            return used ? nil : event
        }
    }

    private func time(_ x: CGFloat, _ width: CGFloat) -> Double {
        min(max(0, Double(x / width) * editor.duration), editor.duration)
    }

    private func content(_ width: CGFloat) -> some View {
        let rows = editor.rows
        let selection = editor.selection
        let tiles = Int((width / Self.tile).rounded(.up))
        return ZStack(alignment: .topLeading) {
            LazyHStack(spacing: 0) {
                ForEach(0..<tiles, id: \.self) { i in
                    TimelineTile(start: CGFloat(i) * Self.tile, width: width, duration: editor.duration,
                                 zoom: editor.zoom, rows: rows, selection: selection,
                                 peaks: editor.preview?.peaks ?? [], beats: editor.preview?.beats ?? [],
                                 bars: Set(editor.preview?.bars ?? []))
                        .frame(width: min(Self.tile, width - CGFloat(i) * Self.tile), height: Self.height)
                }
            }
            if case let .boundary(_, time?)? = drag {
                Rectangle().fill(.white).frame(width: 2, height: Self.height - 24)
                    .offset(x: CGFloat(time / editor.duration) * width - 1, y: 24)
            }
            Rectangle().fill(.red).frame(width: 1.5, height: 162)
                .offset(x: CGFloat(editor.duration > 0 ? editor.position / editor.duration : 0) * width, y: 20)
                .allowsHitTesting(false)
        }
        .frame(width: width, height: Self.height, alignment: .topLeading)
        .contentShape(Rectangle())
        .gesture(DragGesture(minimumDistance: 0, coordinateSpace: .local)
            .onChanged { dragChanged($0, width) }
            .onEnded { dragEnded($0, width) })
        .onContinuousHover(coordinateSpace: .local) { phase in
            if case let .active(point) = phase {
                hover = point   // kept when the pointer leaves: the menu acts on it
                hovering = true
            } else {
                hovering = false
            }
        }
        .contextMenu { menu(width) }
    }

    private func dragChanged(_ value: DragGesture.Value, _ width: CGFloat) {
        guard editor.duration > 0 else { return }
        let rows = editor.rows
        if drag == nil {
            let at = value.startLocation
            if Self.strip.contains(at.y) {
                let edge = rows.indices.dropLast().first {
                    abs(CGFloat(rows[$0].end / editor.duration) * width - at.x) <= 6
                }
                if let edge, editor.editable { drag = .boundary(left: edge, time: nil) }
                else { drag = .section(editor.row(at: time(at.x, width))) }
            } else if Self.wave.contains(at.y) {
                drag = .seek
            } else {
                drag = .section(nil)
            }
        }
        switch drag {
        case .seek?:
            editor.seek(time(value.location.x, width))
        case let .boundary(left, previous)?:
            guard previous != nil || abs(value.translation.width) >= 3, left + 1 < rows.count else { return }
            let start = rows[left].start, end = rows[left + 1].end
            let x = value.location.x
            let to: Double
            if x <= CGFloat(start / editor.duration) * width + 8 { to = start }
            else if x >= CGFloat(end / editor.duration) * width - 8 { to = end }
            else { to = SongFormEditor.snapOrFree(editor.preview?.beats ?? [], time(x, width), start, end) }
            drag = .boundary(left: left, time: to)
        default:
            break
        }
    }

    private func dragEnded(_ value: DragGesture.Value, _ width: CGFloat) {
        let flags = NSEvent.modifierFlags
        switch drag {
        case let .boundary(left, to?)?:
            editor.move(boundary: left, to: to)
        case .boundary(_, nil)?:
            if let i = editor.row(at: time(value.location.x, width)) {
                editor.select(i, extend: flags.contains(.shift), toggle: flags.contains(.command))
            }
        case let .section(i?)?:
            editor.select(i, extend: flags.contains(.shift), toggle: flags.contains(.command))
        case .section(nil)?:
            editor.selection = []
        default:
            break
        }
        drag = nil
    }

    /// The menu acts on the selection, or on the section under the pointer when that isn't part of it.
    private func target(_ width: CGFloat) {
        if let i = editor.row(at: time(hover.x, width)), !editor.selection.contains(i) {
            editor.select(i, extend: false, toggle: false)
        }
    }

    @ViewBuilder private func menu(_ width: CGFloat) -> some View {
        Group {
            Button("Auto analysis") {
                target(width)
                Task { await editor.autoAnalyse(model.workspace) }
            }
            Button("Reset to original analysis") { target(width); editor.resetToAnalysis() }
            Divider()
            Button("Split here") { target(width); editor.split(at: time(hover.x, width)) }
            Button("Split in half") { target(width); editor.split(at: nil) }
            Button("Rename…") { target(width); rename() }
            Button("Merge") { editor.merge() }.disabled(editor.selection.count < 2)
            Divider()
            ForEach(SongEditorModel.sectionTypes, id: \.self) { type in
                Button(SongEditorModel.sectionName(type)) { target(width); editor.setType(type) }
            }
        }
        .disabled(!editor.editable)
    }
}

/// One stretch of the timeline: a long song zoomed in is too wide to draw in one piece.
private struct TimelineTile: View {
    let start: CGFloat
    let width: CGFloat
    let duration: Double
    let zoom: Double
    let rows: [SongRow]
    let selection: Set<Int>
    let peaks: [Float]
    let beats: [Double]
    let bars: Set<Int>

    static func color(_ name: String) -> Color {
        let rgb: SIMD3<Float> = switch name {
        case "outro": [0.15, 0.20, 0.30]
        case "verse": [0.06, 0.30, 0.80]
        case "chorus": [0.75, 0.15, 0.65]
        case "bridge": [0.05, 0.65, 0.82]
        default: Sections.color(name)
        }
        return Color(red: Double(rgb.x), green: Double(rgb.y), blue: Double(rgb.z)).opacity(name.isEmpty ? 0.3 : 0.85)
    }

    var body: some View {
        Canvas { context, size in
            guard duration > 0 else { return }
            context.translateBy(x: -start, y: 0)
            let shown = (start - 100)...(start + size.width + 100)
            func x(_ time: Double) -> CGFloat { CGFloat(time / duration) * width }

            let step = duration / max(1, (8 * zoom).rounded())
            for tick in stride(from: 0, to: duration, by: step) where shown.contains(x(tick)) {
                context.fill(Path(CGRect(x: x(tick), y: 18, width: 1, height: 6)), with: .color(.white.opacity(0.4)))
                context.draw(Text(SongTimelineView.clock(tick)).font(.caption2).foregroundStyle(.white.opacity(0.6)),
                             at: CGPoint(x: x(tick) + 3, y: 10), anchor: .leading)
            }

            for (i, row) in rows.enumerated() where x(row.end) >= shown.lowerBound && x(row.start) <= shown.upperBound {
                let rect = CGRect(x: x(row.start) + 0.5, y: 28, width: max(1, x(row.end) - x(row.start) - 1), height: 34)
                context.fill(Path(roundedRect: rect, cornerRadius: 3), with: .color(Self.color(row.name)))
                if selection.contains(i) {
                    context.stroke(Path(roundedRect: rect.insetBy(dx: 1, dy: 1), cornerRadius: 3), with: .color(.white), lineWidth: 2)
                }
                context.drawLayer { layer in
                    layer.clip(to: Path(rect.insetBy(dx: 5, dy: 0)))
                    layer.draw(Text(row.label ?? SongEditorModel.sectionName(row.name)).font(.caption.bold()).foregroundStyle(.white),
                               at: CGPoint(x: rect.minX + 7, y: rect.midY), anchor: .leading)
                }
            }

            if !peaks.isEmpty {
                var wave = Path()
                for px in stride(from: max(0, start), to: min(width, start + size.width), by: 1) {
                    let i = min(peaks.count - 1, Int(px / width * CGFloat(peaks.count)))
                    let next = min(peaks.count, max(i + 1, Int((px + 1) / width * CGFloat(peaks.count))))
                    let h = max(1, CGFloat(peaks[i..<next].max() ?? 0) * 112)
                    wave.addRect(CGRect(x: px, y: 126 - h / 2, width: 1, height: h))
                }
                context.fill(wave, with: .color(Color(red: 0.3, green: 0.65, blue: 0.95)))
            }

            if beats.count > 1 {
                let spacing = width * CGFloat((beats[beats.count - 1] - beats[0]) / Double(beats.count - 1) / duration)
                for (i, beat) in beats.enumerated() where shown.contains(x(beat)) {
                    let bar = bars.contains(i)
                    guard spacing >= 8 || (bar && spacing * 4 >= 4) else { continue }
                    context.fill(Path(CGRect(x: x(beat), y: 70, width: bar ? 1.2 : 0.5, height: 112)),
                                 with: .color(.white.opacity(bar ? 0.45 : 0.2)))
                }
            }

            for (i, row) in rows.enumerated() where shown.contains(x(row.start)) {
                context.fill(Path(CGRect(x: x(row.start), y: 70, width: 2.5, height: 112)), with: .color(Self.color(row.name)))
                if i > 0 {   // the handle that moves this boundary
                    context.fill(Path(roundedRect: CGRect(x: x(row.start) - 3, y: 33, width: 6, height: 24), cornerRadius: 3),
                                 with: .color(.white.opacity(0.85)))
                }
            }
        }
    }
}
