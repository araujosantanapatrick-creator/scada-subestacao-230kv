using GOOSE_Subscriber.Protocol;

namespace GOOSE_Subscriber.Validation;

public sealed class GooseSubscription
{
    public string Name { get; set; } = "";

    public ushort? AppId { get; set; }
    public string? DestinationMac { get; set; }
    public string? GoCbRef { get; set; }
    public string? DataSet { get; set; }
    public string? GoId { get; set; }
    public uint? ConfRev { get; set; }
    public uint? ExpectedEntries { get; set; }

    public bool Enabled { get; set; } = true;

    public bool Matches(GoosePacket packet)
    {
        if (!Enabled)
            return false;

        if (AppId.HasValue && AppId.Value != packet.AppId)
            return false;

        if (!MatchesMac(DestinationMac, packet.DestinationMac))
            return false;

        if (!MatchesText(GoCbRef, packet.GoCbRef))
            return false;

        if (!MatchesText(DataSet, packet.DataSet))
            return false;

        if (ConfRev.HasValue && ConfRev.Value != packet.ConfRev)
            return false;

        if (ExpectedEntries.HasValue &&
            ExpectedEntries.Value != packet.NumDatSetEntries)
            return false;

        return true;
    }

    private static bool MatchesText(string? expected, string actual)
    {
        return string.IsNullOrWhiteSpace(expected) ||
               string.Equals(expected, actual, StringComparison.Ordinal);
    }

    private static bool MatchesMac(string? expected, string actual)
    {
        if (string.IsNullOrWhiteSpace(expected))
            return true;

        string normalizedExpected = NormalizeMac(expected);
        string normalizedActual = NormalizeMac(actual);

        return string.Equals(
            normalizedExpected,
            normalizedActual,
            StringComparison.OrdinalIgnoreCase);
    }

    private static string NormalizeMac(string mac)
    {
        return new string(mac.Where(Uri.IsHexDigit).ToArray())
            .ToUpperInvariant();
    }
}