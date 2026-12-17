using GOOSE_Subscriber.Protocol;

namespace GOOSE_Subscriber.Processing;

public enum GooseQualityStatus
{
    Initializing,
    Good,
    Expired,
    Simulated,
    CommissioningRequired
}

public sealed record GooseQualityResult(
    string GoCbRef,
    GooseQualityStatus Status,
    DateTimeOffset LastReceived,
    DateTimeOffset ExpiresAt,
    bool IsExpired,
    bool IsSimulation,
    bool NdsCom);

public sealed class QualityManager
{
    private sealed class PublicationQuality
    {
        public DateTimeOffset LastReceived { get; set; }
        public DateTimeOffset ExpiresAt { get; set; }
        public GooseQualityStatus Status { get; set; }
        public bool Simulation { get; set; }
        public bool NdsCom { get; set; }
        public bool Initialized { get; set; }
    }

    private readonly Dictionary<string, PublicationQuality> _publications = new();

    public GooseQualityResult Update(GoosePacket packet)
    {
        DateTimeOffset now = DateTimeOffset.UtcNow;

        if (!_publications.TryGetValue(packet.GoCbRef, out var quality))
        {
            quality = new PublicationQuality();
            _publications[packet.GoCbRef] = quality;
        }

        quality.LastReceived = now;
        quality.ExpiresAt = now.AddMilliseconds(packet.TimeAllowedToLive);
        quality.Simulation = packet.Simulation;
        quality.NdsCom = packet.NdsCom;
        quality.Initialized = true;

        quality.Status = packet.NdsCom
            ? GooseQualityStatus.CommissioningRequired
            : packet.Simulation
                ? GooseQualityStatus.Simulated
                : GooseQualityStatus.Good;

        return CreateResult(packet.GoCbRef, quality, now);
    }

    public IReadOnlyList<GooseQualityResult> CheckTimeouts()
    {
        DateTimeOffset now = DateTimeOffset.UtcNow;
        var results = new List<GooseQualityResult>();

        foreach (var entry in _publications)
        {
            var quality = entry.Value;

            if (quality.Initialized && now >= quality.ExpiresAt)
                quality.Status = GooseQualityStatus.Expired;

            results.Add(CreateResult(entry.Key, quality, now));
        }

        return results;
    }

    public GooseQualityResult? GetStatus(string goCbRef)
    {
        if (!_publications.TryGetValue(goCbRef, out var quality))
            return null;

        DateTimeOffset now = DateTimeOffset.UtcNow;

        if (quality.Initialized && now >= quality.ExpiresAt)
            quality.Status = GooseQualityStatus.Expired;

        return CreateResult(goCbRef, quality, now);
    }

    private static GooseQualityResult CreateResult(
        string key,
        PublicationQuality quality,
        DateTimeOffset now)
    {
        bool expired = quality.Initialized && now >= quality.ExpiresAt;

        return new GooseQualityResult(
            key,
            quality.Status,
            quality.LastReceived,
            quality.ExpiresAt,
            expired,
            quality.Simulation,
            quality.NdsCom);
    }
}
