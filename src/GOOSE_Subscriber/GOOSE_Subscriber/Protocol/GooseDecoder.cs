
using System.Buffers.Binary;
using System.Text;

namespace GOOSE_Subscriber.Protocol;

public static class GooseDecoder
{
    public static bool TryDecode(
        byte[] frameData,
        EthernetFrame ethernet,
        out GoosePacket? packet)
    {
        packet = null;

        if (frameData == null || ethernet == null)
            return false;

        int payloadOffset = ethernet.PayloadOffset;

        if (payloadOffset < 0 ||
            payloadOffset + 8 > frameData.Length)
            return false;

        ushort appId = ReadUInt16(frameData, payloadOffset);
        ushort gooseLength = ReadUInt16(frameData, payloadOffset + 2);

        if (gooseLength < 8 ||
            gooseLength > frameData.Length - payloadOffset)
            return false;

        int apduOffset = payloadOffset + 8;
        int apduLength = gooseLength - 8;

        if (apduLength < 2 ||
            apduOffset + apduLength > frameData.Length)
            return false;

        ReadOnlySpan<byte> apdu =
            frameData.AsSpan(apduOffset, apduLength);

        int offset = 0;

        if (!BerDecoder.TryRead(apdu, ref offset, out BerElement? root) ||
            root == null ||
            root.Tag != 0x61)
            return false;

        var result = new GoosePacket
        {
            SourceMac = ethernet.SourceMac,
            DestinationMac = ethernet.DestinationMac,
            HasVlan = ethernet.HasVlan,
            VlanId = ethernet.VlanId,
            VlanPriority = ethernet.Priority,
            AppId = appId,
            Length = gooseLength
        };

        ReadOnlySpan<byte> fields = root.Value;
        int fieldOffset = 0;

        while (fieldOffset < fields.Length)
        {
            if (!BerDecoder.TryRead(
                fields,
                ref fieldOffset,
                out BerElement? field) ||
                field == null)
                return false;

            switch (field.Tag)
            {
                case 0x80:
                    result.GoCbRef = DecodeString(field.Value);
                    break;

                case 0x81:
                    if (!TryDecodeUInt(field.Value, out uint ttl))
                        return false;

                    result.TimeAllowedToLive = ttl;
                    break;

                case 0x82:
                    result.DataSet = DecodeString(field.Value);
                    break;

                case 0x83:
                    result.GoId = DecodeString(field.Value);
                    break;

                case 0x84:
                    if (field.Value.Length != 8 ||
                        !TryDecodeTimestamp(
                            field.Value,
                            out DateTimeOffset timestamp))
                        return false;

                    result.Timestamp = timestamp;
                    break;

                case 0x85:
                    if (!TryDecodeUInt(field.Value, out uint stNum))
                        return false;

                    result.StNum = stNum;
                    break;

                case 0x86:
                    if (!TryDecodeUInt(field.Value, out uint sqNum))
                        return false;

                    result.SqNum = sqNum;
                    break;

                case 0x87:
                    if (!TryDecodeBoolean(field.Value, out bool simulation))
                        return false;

                    result.Simulation = simulation;
                    break;

                case 0x88:
                    if (!TryDecodeUInt(field.Value, out uint confRev))
                        return false;

                    result.ConfRev = confRev;
                    break;

                case 0x89:
                    if (!TryDecodeBoolean(field.Value, out bool ndsCom))
                        return false;

                    result.NdsCom = ndsCom;
                    break;

                case 0x8A:
                    if (!TryDecodeUInt(
                        field.Value,
                        out uint numEntries))
                        return false;

                    result.NumDatSetEntries = numEntries;
                    break;

                case 0xAB:
                    result.AllData = new List<GooseDataValue>
                    {
                        new GooseDataValue
                        {
                            BerTag = field.Tag,
                            DataType = "Raw",
                            Value = field.Value
                        }
                    };
                    break;
            }
        }

        if (string.IsNullOrWhiteSpace(result.GoCbRef))
            return false;

        packet = result;
        return true;
    }

    private static bool TryDecodeTimestamp(
        byte[] data,
        out DateTimeOffset timestamp)
    {
        timestamp = default;

        if (data.Length != 8)
            return false;

        uint seconds =
            BinaryPrimitives.ReadUInt32BigEndian(
                data.AsSpan(0, 4));

        uint fraction =
            ((uint)data[4] << 16) |
            ((uint)data[5] << 8) |
            data[6];

        try
        {
            long ticks =
                (long)fraction *
                TimeSpan.TicksPerSecond /
                16_777_216;

            timestamp =
                DateTimeOffset.FromUnixTimeSeconds(seconds)
                    .AddTicks(ticks);

            return true;
        }
        catch (ArgumentOutOfRangeException)
        {
            return false;
        }
    }

    private static bool TryDecodeUInt(
        byte[] data,
        out uint value)
    {
        value = 0;

        if (data.Length == 0 || data.Length > 5)
            return false;

        int start = 0;

        if (data.Length == 5)
        {
            if (data[0] != 0)
                return false;

            start = 1;
        }

        ulong result = 0;

        for (int i = start; i < data.Length; i++)
            result = (result << 8) | data[i];

        if (result > uint.MaxValue)
            return false;

        value = (uint)result;
        return true;
    }

    private static bool TryDecodeBoolean(
        byte[] data,
        out bool value)
    {
        value = false;

        if (data.Length != 1)
            return false;

        value = data[0] != 0;
        return true;
    }

    private static string DecodeString(byte[] data)
    {
        return Encoding.UTF8.GetString(data);
    }

    private static ushort ReadUInt16(byte[] data, int offset)
    {
        return BinaryPrimitives.ReadUInt16BigEndian(
            data.AsSpan(offset, 2));
    }
}
