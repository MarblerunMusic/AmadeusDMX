// The Songs page's logic: section editing, the worker's progress lines, VirtualDJ lists and what the engine is sent.
import Foundation
import Testing
@testable import AmadeusKit

@Suite struct SongEditorTests {
    private let automatic = [SongRow(start: 0, end: 10, name: "intro", manual: false),
                             SongRow(start: 10, end: 30, name: "verse", manual: false)]

    private func shown(_ state: SongFormEditor.State) -> [SongRow] {
        SongFormEditor.rows(automatic, state, duration: 30)
    }

    @Test func splitSnapsToABeatAndMergeJoinsAgain() throws {
        let split = try SongFormEditor.split(.init(), row: automatic[1], at: 19.6, beats: [10, 15, 20, 25, 30])
        #expect(shown(split).map(\.start) == [0, 10, 20])
        #expect(shown(split).map(\.name) == ["intro", "verse", "verse"])

        let merged = try SongFormEditor.merge(split, selected: Array(shown(split).dropFirst()))
        #expect(shown(merged).map(\.end) == [10, 30])
        #expect(throws: (any Error).self) { try SongFormEditor.merge(split, selected: [shown(split)[0], shown(split)[2]]) }
    }

    @Test func movingABoundaryToTheEndLeavesOneSection() throws {
        let moved = try SongFormEditor.move(.init(), rows: automatic, left: 0, to: 14)
        #expect(shown(moved).map(\.end) == [14, 30])

        let gone = try SongFormEditor.move(.init(), rows: automatic, left: 0, to: 0)
        #expect(shown(gone).map(\.name) == ["verse"])
        #expect(throws: (any Error).self) { try SongFormEditor.move(.init(), rows: automatic, left: 0, to: 0.05) }
    }

    @Test func resettingATypeKeepsTheCustomName() {
        var state = SongFormEditor.label(.init(), duration: 30, selected: [automatic[1]], names: ["drop"])
        state = SongFormEditor.rename(state, selected: [automatic[1]], to: "Big one")
        state = SongFormEditor.label(state, duration: 30, selected: [automatic[1]], names: [nil])
        #expect(shown(state).map(\.name) == ["intro", "verse"])
        #expect(shown(state)[1].label == "Big one")
    }

    @Test func progressLines() {
        #expect(PreparationLine.parse("AMADEUS_PREPARATION instruments 42") == .progress(stage: "instruments", percent: 42))
        #expect(PreparationLine.parse("AMADEUS_PREPARATION audio_loading -") == .progress(stage: "audio_loading", percent: nil))
        #expect(PreparationLine.parse("AMADEUS_PREPARATION instruments 101") == .invalid)
        #expect(PreparationLine.parse("loading model") == .other)
    }

    @Test func playlistPathsAndNames() {
        let tracks = VirtualDJLibrary.playlist(
            "#EXTM3U\n#EXTVDJ:<artist>A &amp; B</artist><title>Song</title>\nmissing.mp3\nC:\\Music\\x.mp3\nnetsearch://123\n",
            folder: URL(fileURLWithPath: "/nowhere"))
        #expect(tracks.map(\.state) == [.missing, .unresolved, .unsupported])
        #expect(tracks[0].path == "/nowhere/missing.mp3")
        #expect(tracks[0].artist == "A & B")
        #expect(tracks[0].name == "Song")
    }

    @Test func nothingSavedIsSentAsNull() throws {
        let snapshot = try JSONDecoder().decode(SongSnapshot.self, from: Data(
            #"{"content":"c","location":"l","duration":1,"saved":null}"#.utf8))
        let sent = try #require(String(data: JSONEncoder().encode(snapshot), encoding: .utf8))
        #expect(sent.contains(#""saved":null"#))
    }
}
