namespace GOOSE_Subscriber.Protocol;

public sealed class EthernetFrame
{
    public string DestinationMac { get; private set; } = "";
    public string SourceMac { get; private set; } = "";
    public ushort EtherType { get; private set; }
    public bool HasVlan { get; private set; }
    public ushort VlanId { get; private set; }
    public byte Priority { get; private set; }
    public int PayloadOffset { get; private set; }
    public int PayloadLength { get; private set; }

    public static bool TryParse(byte[] data, out EthernetFrame? frame)
    {
        frame = null;

        if (data == null || data.Length < 14)
            return false;

        var result = new EthernetFrame
        {
            DestinationMac = FormatMac(data, 0),
            SourceMac = FormatMac(data, 6)
        };

        ushort etherType = ReadUInt16(data, 12);
        int offset = 14;

        if (etherType == 0x8100 || etherType == 0x88A8)
        {
            if (data.Length < 18)
                return false;

            ushort vlanTag = ReadUInt16(data, 14);

            result.HasVlan = true;
            result.Priority = (byte)((vlanTag >> 13) & 0x07);
            result.VlanId = (ushort)(vlanTag & 0x0FFF);

            etherType = ReadUInt16(data, 16);
            offset = 18;

            // VLAN empilhada (QinQ)
            while (etherType == 0x8100 || etherType == 0x88A8)
            {
                if (data.Length < offset + 4)
                    return false;

                vlanTag = ReadUInt16(data, offset);

                result.Priority = (byte)((vlanTag >> 13) & 0x07);
                result.VlanId = (ushort)(vlanTag & 0x0FFF);

                etherType = ReadUInt16(data, offset + 2);
                offset += 4;
            }
        }

        result.EtherType = etherType;
        result.PayloadOffset = offset;
        result.PayloadLength = data.Length - offset;

        frame = result;
        return true;
    }

    private static ushort ReadUInt16(byte[] data, int offset)
    {
        return (ushort)((data[offset] << 8) | data[offset + 1]);
    }

    private static string FormatMac(byte[] data, int offset)
    {
        return string.Join(":",
            data.Skip(offset).Take(6).Select(b => b.ToString("X2")));
    }
}
