namespace GOOSE_Subscriber.Protocol;

public sealed class GoosePacket
{
    public string SourceMac { get; set; } = "";
    public string DestinationMac { get; set; } = "";

    public bool HasVlan { get; set; }
    public ushort VlanId { get; set; }
    public byte VlanPriority { get; set; }

    public ushort AppId { get; set; }
    public ushort Length { get; set; }

    public string GoCbRef { get; set; } = "";
    public uint TimeAllowedToLive { get; set; }

    public string DataSet { get; set; } = "";
    public string GoId { get; set; } = "";

    public DateTimeOffset? Timestamp { get; set; }

    public uint StNum { get; set; }
    public uint SqNum { get; set; }

    public bool Simulation { get; set; }
    public uint ConfRev { get; set; }
    public bool NdsCom { get; set; }

    public uint NumDatSetEntries { get; set; }

    public List<GooseDataValue> AllData { get; set; } = new();

    public DateTimeOffset ReceivedAt { get; set; } =
        DateTimeOffset.UtcNow;
}

public sealed class GooseDataValue
{
    public byte BerTag { get; set; }
    public string DataType { get; set; } = "";
    public object? Value { get; set; }
    public List<GooseDataValue> Children { get; set; } = new();
}
