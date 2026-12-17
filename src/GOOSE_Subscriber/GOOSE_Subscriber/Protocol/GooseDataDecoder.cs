using System.Buffers.Binary;
using System.Numerics;
using System.Text;

namespace GOOSE_Subscriber.Protocol;

public static class GooseDataDecoder
{
    public static bool TryDecode(
        byte[] data,
        out List<GooseDataValue> values)
    {
        values = new List<GooseDataValue>();

        if (data == null)
            return false;

        return DecodeElements(data, values, 0);
    }

    private static bool DecodeElements(
        ReadOnlySpan<byte> data,
        List<GooseDataValue> values,
        int depth)
    {
        if (depth > 32)
            return false;

        int offset = 0;

        while (offset < data.Length)
        {
            if (!BerDecoder.TryRead(data, ref offset, out BerElement? element)
                || element == null)
                return false;

            var decoded = new GooseDataValue
            {
                BerTag = element.Tag,
                DataType = GetTypeName(element.Tag)
            };

            switch (element.Tag)
            {
                case 0xA1: // Array
                case 0xA2: // Structure
                    if (!DecodeElements(
                        element.Value,
                        decoded.Children,
                        depth + 1))
                        return false;

                    decoded.Value = decoded.Children;
                    break;

                case 0x83: // Boolean
                    if (element.Length != 1)
                        return false;

                    decoded.Value = element.Value[0] != 0;
                    break;

                case 0x84: // Bit String
                    if (element.Length < 1 || element.Value[0] > 7)
                        return false;

                    decoded.Value = DecodeBitString(element.Value);
                    break;

                case 0x85: // Integer
                    if (element.Length == 0)
                        return false;

                    decoded.Value = new BigInteger(
                        element.Value,
                        isUnsigned: false,
                        isBigEndian: true);
                    break;

                case 0x86: // Unsigned
                    if (element.Length == 0)
                        return false;

                    decoded.Value = new BigInteger(
                        element.Value,
                        isUnsigned: true,
                        isBigEndian: true);
                    break;

                case 0x87: // Floating Point
                    if (!TryDecodeFloat(element.Value, out double number))
                        return false;

                    decoded.Value = number;
                    break;

                case 0x89: // Octet String
                    decoded.Value = element.Value.ToArray();
                    break;

                case 0x8A: // Visible String
                case 0x8B: // Generalized Time
                    decoded.Value = Encoding.ASCII.GetString(element.Value);
                    break;

                case 0x8C: // Binary Time
                    if (element.Length != 4 && element.Length != 6)
                        return false;

                    decoded.Value = Convert.ToHexString(element.Value);
                    break;

                case 0x8D: // BCD
                    if (element.Length == 0)
                        return false;

                    decoded.Value = DecodeBcd(element.Value);
                    break;

                case 0x91: // UTC Time
                    if (element.Length != 8)
                        return false;

                    decoded.Value = DecodeUtcTime(element.Value);
                    break;

                default:
                    // Preserva tipos desconhecidos sem descartar os dados.
                    decoded.DataType = $"Unknown (0x{element.Tag:X2})";
                    decoded.Value = element.Value.ToArray();
                    break;
            }

            values.Add(decoded);
        }

        return true;
    }

    private static string GetTypeName(byte tag)
    {
        return tag switch
        {
            0xA1 => "Array",
            0xA2 => "Structure",
            0x83 => "Boolean",
            0x84 => "Bit String",
            0x85 => "Integer",
            0x86 => "Unsigned",
            0x87 => "Floating Point",
            0x89 => "Octet String",
            0x8A => "Visible String",
            0x8B => "Generalized Time",
            0x8C => "Binary Time",
            0x8D => "BCD",
            0x91 => "UTC Time",
            _ => $"Unknown (0x{tag:X2})"
        };
    }

    private static string DecodeBitString(byte[] data)
    {
        int unusedBits = data[0];
        var bits = new StringBuilder();

        for (int i = 1; i < data.Length; i++)
        {
            string current = Convert.ToString(data[i], 2).PadLeft(8, '0');
            bits.Append(current);
        }

        if (unusedBits > 0)
            bits.Length -= unusedBits;

        return bits.ToString();
    }

    private static bool TryDecodeFloat(
        byte[] data,
        out double value)
    {
        value = 0;

        if (data.Length < 2)
            return false;

        // Primeiro octeto indica o formato: 32 ou 64 bits.
        if (data[0] == 0x08 && data.Length == 5)
        {
            int bits = BinaryPrimitives.ReadInt32BigEndian(
                data.AsSpan(1, 4));

            value = BitConverter.Int32BitsToSingle(bits);
            return true;
        }

        if (data[0] == 0x10 && data.Length == 9)
        {
            long bits = BinaryPrimitives.ReadInt64BigEndian(
                data.AsSpan(1, 8));

            value = BitConverter.Int64BitsToDouble(bits);
            return true;
        }

        return false;
    }

    private static string DecodeBcd(byte[] data)
    {
        var result = new StringBuilder();

        foreach (byte b in data)
        {
            result.Append((b >> 4) & 0x0F);
            result.Append(b & 0x0F);
        }

        return result.ToString();
    }

    private static DateTimeOffset DecodeUtcTime(byte[] data)
    {
        uint seconds = BinaryPrimitives.ReadUInt32BigEndian(
            data.AsSpan(0, 4));

        uint fraction = (uint)(
            (data[4] << 16) |
            (data[5] << 8) |
            data[6]);

        long ticks = (long)(
            fraction * (double)TimeSpan.TicksPerSecond / 16777216.0);

        return DateTimeOffset
            .FromUnixTimeSeconds(seconds)
            .AddTicks(ticks);
    }
}
