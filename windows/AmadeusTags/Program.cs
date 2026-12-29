using TagLibSharp2.Core;
using TagLibSharp2.Aac;
using TagLibSharp2.Aiff;
using TagLibSharp2.Mp4;
using TagLibSharp2.Mpeg;
using TagLibSharp2.Ogg;
using TagLibSharp2.Riff;
using TagLibSharp2.Xiph;

const string field = "AMID";
try
{
    if (args.Length is < 2 or > 3 || (args[0] != "read" && args[0] != "write"))
        throw new ArgumentException("Expected read FILE or write FILE ID.");
    var file = MediaFile.Read(args[1]);
    if (!file.IsSuccess || file.Tag is null || file.File is null)
        throw new InvalidDataException(file.Error ?? "Unsupported audio file.");
    if (args[0] == "read")
    {
        var values = file.Tag.GetCustomField(field);
        if (values.Count > 1) throw new InvalidDataException("Multiple Amadeus song IDs.");
        if (values.Count == 1)
        {
            if (!Guid.TryParseExact(values[0], "N", out _))
                throw new InvalidDataException("Invalid Amadeus song ID.");
            Console.WriteLine(values[0]);
        }
        return;
    }
    if (args.Length != 3 || !Guid.TryParseExact(args[2], "N", out _))
        throw new ArgumentException("Invalid song ID.");
    using (var stream = File.OpenRead(args[1]))
    {
        Span<byte> header = stackalloc byte[4];
        if (stream.Read(header) == header.Length && header[..3].SequenceEqual("ID3"u8) && header[3] == 2)
            throw new InvalidDataException("ID3v2.2 files cannot yet be tagged without changing other metadata.");
    }
    file.Tag.SetCustomField(field, args[2]);
    var saved = file.File switch
    {
        Mp3File mp3 => mp3.SaveToFile(),
        FlacFile flac => flac.SaveToFile(),
        WavFile wav => wav.SaveToFile(),
        Mp4File mp4 => mp4.SaveToFile(),
        OggVorbisFile vorbis => vorbis.SaveToFile(),
        OggOpusFile opus => opus.SaveToFile(),
        OggFlacFile oggFlac => oggFlac.SaveToFile(),
        AiffFile aiff => aiff.SaveToFile(),
        AacFile aac => aac.SaveToFile(),
        _ => throw new InvalidDataException("This audio format cannot yet be tagged.")
    };
    if (!saved.IsSuccess) throw new IOException(saved.Error ?? "Could not save the song ID.");
    var check = MediaFile.Read(args[1]);
    if (!check.IsSuccess || check.Tag is null ||
        !check.Tag.GetCustomField(field).SequenceEqual(new[] { args[2] }))
        throw new InvalidDataException("The saved Amadeus song ID could not be verified.");
}
catch (Exception error) when (error is IOException or ArgumentException or UnauthorizedAccessException)
{
    Console.Error.WriteLine(error.Message);
    Environment.ExitCode = 1;
}
