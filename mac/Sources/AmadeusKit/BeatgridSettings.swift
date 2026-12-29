import Foundation

extension Workspace {
    public var beatgridSettingsFile: URL { data.appending(path: "config/beatgrid.json") }

    public func useVirtualDJBeatgrid() throws -> Bool {
        let contents: Data
        do {
            contents = try Data(contentsOf: beatgridSettingsFile)
        } catch {
            let failure = error as NSError
            if failure.domain == NSCocoaErrorDomain &&
                (failure.code == NSFileReadNoSuchFileError || failure.code == NSFileNoSuchFileError) {
                return true
            }
            throw error
        }
        let object = try JSONSerialization.jsonObject(with: contents, options: [.fragmentsAllowed])
        guard let settings = object as? [String: Any], let lighting = settings["lighting"] as? String else {
            throw BeatgridSettingsError.invalid
        }
        switch lighting {
        case "virtualdj": return true
        case "amadeus": return false
        default: throw BeatgridSettingsError.invalid
        }
    }

    public func setVirtualDJBeatgrid(_ enabled: Bool) throws {
        let contents = try JSONSerialization.data(withJSONObject: ["lighting": enabled ? "virtualdj" : "amadeus"])
        try FileManager.default.createDirectory(at: beatgridSettingsFile.deletingLastPathComponent(), withIntermediateDirectories: true)
        try contents.write(to: beatgridSettingsFile, options: .atomic)
    }
}

public enum BeatgridSettingsError: LocalizedError {
    case invalid

    public var errorDescription: String? { "Invalid beatgrid setting." }
}
