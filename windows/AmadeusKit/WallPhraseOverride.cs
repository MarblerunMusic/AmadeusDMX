namespace AmadeusKit;

/// Tracks the phrase in which a manual wall scene was chosen.
public sealed class WallPhraseOverride
{
    (string Track, int Phrase)? _selectedAt;

    public void Select((string Track, int Phrase)? current) => _selectedAt = current;

    public bool Changed((string Track, int Phrase)? current)
    {
        if (current is null) return false;
        if (_selectedAt is { } selected && selected != current.Value)
        {
            _selectedAt = null;
            return true;
        }
        _selectedAt = current;
        return false;
    }
}
