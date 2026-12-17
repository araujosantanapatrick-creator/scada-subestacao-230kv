namespace GOOSE_Subscriber.Protocol;

public sealed record BerElement(
    byte Tag,
    int Length,
    byte[] Value,
    int Offset);

public static class BerDecoder
{
    public static bool TryRead(
        ReadOnlySpan<byte> data,
        ref int offset,
        out BerElement? element)
    {
        element = null;

        if (offset < 0 || offset >= data.Length)
            return false;

        int start = offset;
        byte tag = data[offset++];

        if (offset >= data.Length)
            return false;

        byte firstLength = data[offset++];
        int length;

        if ((firstLength & 0x80) == 0)
        {
            length = firstLength;
        }
        else
        {
            int lengthBytes = firstLength & 0x7F;

            if (lengthBytes == 0 ||
                lengthBytes > 4 ||
                offset + lengthBytes > data.Length)
                return false;

            length = 0;

            for (int i = 0; i < lengthBytes; i++)
            {
                if (length > (int.MaxValue >> 8))
                    return false;

                length = (length << 8) | data[offset++];
            }
        }

        if (length < 0 || length > data.Length - offset)
            return false;

        byte[] value = data.Slice(offset, length).ToArray();

        element = new BerElement(
            tag,
            length,
            value,
            start);

        offset += length;

        return true;
    }
}
