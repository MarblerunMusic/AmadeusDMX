import Foundation
import Testing
@testable import AmadeusKit

@Suite struct BeatgridSettingsTests {
    @Test func defaultsPersistsAndRejectsInvalidSettings() throws {
        let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
            .appending(path: ".beatgrid-test-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: root) }
        let workspace = Workspace(root: root)
        #expect(try workspace.useVirtualDJBeatgrid())
        try workspace.setVirtualDJBeatgrid(false)
        #expect(try !Workspace(root: root).useVirtualDJBeatgrid())
        try workspace.setVirtualDJBeatgrid(true)
        #expect(try Workspace(root: root).useVirtualDJBeatgrid())
        for invalid in [#"{"lighting":"invalid"}"#, #"{}"#, #"[]"#, #"{"lighting":true}"#] {
            try Data(invalid.utf8).write(to: workspace.beatgridSettingsFile)
            #expect(throws: (any Error).self) { try workspace.useVirtualDJBeatgrid() }
        }
    }
}
