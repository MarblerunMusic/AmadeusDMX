// The timeline's section editing: saved edits lie over the automatic form. Same rules as the Windows app.
import Foundation

public enum SongFormEditor {
    public static let minLength = 0.1
    static let tolerance = 1e-6

    public struct State: Hashable, Sendable {
        public var edits: [SongSection]
        public var labels: [SongLabel]

        public init(edits: [SongSection] = [], labels: [SongLabel] = []) {
            self.edits = edits
            self.labels = labels
        }

        public init(_ saved: SavedSongEdits?) {
            self.init(edits: saved?.edits.sections ?? [], labels: saved?.edits.labels ?? [])
        }
    }

    /// The beat in start…end nearest to time.
    static func nearestBeat(_ beats: [Double], _ time: Double, _ start: Double, _ end: Double) -> Double? {
        beats.filter { $0 >= start - tolerance && $0 <= end + tolerance }.min { abs($0 - time) < abs($1 - time) }
    }

    /// Snapped to a beat where the grid reaches, else the time itself.
    public static func snapOrFree(_ beats: [Double], _ time: Double, _ start: Double, _ end: Double) -> Double {
        if let first = beats.first, let last = beats.last, time >= first, time <= last,
           let beat = nearestBeat(beats, time, start, end) { return beat }
        return min(max(time, start), end)
    }

    /// The sections shown: the automatic ones, the edits laid over them, cut where a custom name starts or ends.
    public static func rows(_ automatic: [SongRow], _ state: State, duration: Double) -> [SongRow] {
        guard let first = automatic.first, let last = automatic.last else { return [] }
        var form = automatic
        if state.edits.contains(where: { $0.start < first.start }) { form[0].start = 0 }
        if state.edits.contains(where: { $0.end > last.end }) { form[form.count - 1].end = duration }
        var rows: [(row: SongRow, edit: SongSection?)] = []
        for phrase in form {
            var cuts: Set<Double> = [phrase.start, phrase.end]
            for edit in state.edits {
                for t in [edit.start, edit.end] where t > phrase.start && t < phrase.end { cuts.insert(t) }
            }
            let sorted = cuts.sorted()
            for (a, b) in zip(sorted, sorted.dropFirst()) {
                let edit = state.edits.first { $0.start <= a && b <= $0.end }
                if let edit, let previous = rows.last, previous.edit == edit, previous.row.end == a {
                    rows[rows.count - 1].row.end = b
                } else {
                    rows.append((SongRow(start: a, end: b, name: edit?.name ?? phrase.name, manual: edit != nil), edit))
                }
            }
        }
        var result: [SongRow] = []
        for (row, _) in rows {
            var cuts: Set<Double> = [row.start, row.end]
            for label in state.labels {
                for t in [label.start, label.end] where t > row.start && t < row.end { cuts.insert(t) }
            }
            let sorted = cuts.sorted()
            for (a, b) in zip(sorted, sorted.dropFirst()) {
                var piece = row
                piece.start = a
                piece.end = b
                piece.label = state.labels.first { $0.start <= a && b <= $0.end }?.text
                result.append(piece)
            }
        }
        return result
    }

    static func replace(_ sections: [SongSection], _ start: Double, _ end: Double, with new: SongSection?) -> [SongSection] {
        var result: [SongSection] = []
        for s in sections {
            if s.end <= start || s.start >= end { result.append(s); continue }
            if s.start < start { result.append(SongSection(start: s.start, end: start, name: s.name)) }
            if s.end > end { result.append(SongSection(start: end, end: s.end, name: s.name)) }
        }
        if let new { result.append(new) }
        return result.sorted { $0.start < $1.start }
    }

    static func replaceLabels(_ labels: [SongLabel], _ start: Double, _ end: Double, with text: String?) -> [SongLabel] {
        var result: [SongLabel] = []
        for l in labels {
            if l.end <= start || l.start >= end { result.append(l); continue }
            if l.start < start { result.append(SongLabel(start: l.start, end: start, text: l.text)) }
            if l.end > end { result.append(SongLabel(start: end, end: l.end, text: l.text)) }
        }
        if let text, !text.isEmpty { result.append(SongLabel(start: start, end: end, text: text)) }
        return result.sorted { $0.start < $1.start }
    }

    private static func set(_ state: State, _ start: Double, _ end: Double, name: String, label: String?) -> State {
        State(edits: replace(state.edits, start, end, with: SongSection(start: start, end: end, name: name)),
              labels: replaceLabels(state.labels, start, end, with: label))
    }

    /// Give the selected sections a type (nil: back to the automatic one).
    public static func label(_ state: State, duration: Double, selected: [SongRow], names: [String?]) -> State {
        var next = state
        for (row, name) in zip(selected, names) {
            let start = max(0, row.start), end = min(duration, row.end)
            guard end > start else { continue }
            if let name {
                next = set(next, start, end, name: name, label: nil)
            } else {
                next.edits = replace(next.edits, start, end, with: nil)   // custom names stay
            }
        }
        return next
    }

    /// A custom name over the selected sections' types (nil or empty: the type's own name).
    public static func rename(_ state: State, selected: [SongRow], to text: String?) -> State {
        var next = state
        for row in selected { next.labels = replaceLabels(next.labels, row.start, row.end, with: text) }
        return next
    }

    public static func split(_ state: State, row: SongRow, at time: Double?, beats: [Double]) throws -> State {
        guard !row.name.isEmpty else { throw EngineError("Choose a section type first.") }
        guard row.end - row.start >= 2 * minLength - tolerance else {
            throw EngineError("A section must be at least 0.1 seconds long.")
        }
        let at = snapOrFree(beats, time ?? (row.start + row.end) / 2, row.start + minLength, row.end - minLength)
        let first = set(state, row.start, at, name: row.name, label: row.label)
        return set(first, at, row.end, name: row.name, label: row.label)
    }

    /// One section from two or more next to each other, with the first one's type and name.
    public static func merge(_ state: State, selected: [SongRow]) throws -> State {
        guard selected.count >= 2 else { throw EngineError("Select at least two adjacent sections.") }
        let sorted = selected.sorted { $0.start < $1.start }
        guard zip(sorted, sorted.dropFirst()).allSatisfy({ abs($0.end - $1.start) <= tolerance }) else {
            throw EngineError("Select adjacent sections to merge.")
        }
        let first = sorted[0]
        guard !first.name.isEmpty else { throw EngineError("Choose a section type first.") }
        return set(state, first.start, sorted[sorted.count - 1].end, name: first.name, label: first.label)
    }

    /// Move the boundary between rows[left] and the next one. Dragged to an end, one section takes both.
    public static func move(_ state: State, rows: [SongRow], left i: Int, to position: Double) throws -> State {
        guard i >= 0, i + 1 < rows.count else { return state }
        let left = rows[i], right = rows[i + 1]
        guard !left.name.isEmpty, !right.name.isEmpty else {
            throw EngineError("Choose section types before moving this boundary.")
        }
        if position <= left.start + tolerance { return set(state, left.start, right.end, name: right.name, label: right.label) }
        if position >= right.end - tolerance { return set(state, left.start, right.end, name: left.name, label: left.label) }
        guard position - left.start >= minLength - tolerance, right.end - position >= minLength - tolerance else {
            throw EngineError("A section must be at least 0.1 seconds long.")
        }
        let first = set(state, left.start, position, name: left.name, label: left.label)
        return set(first, position, right.end, name: right.name, label: right.label)
    }
}
