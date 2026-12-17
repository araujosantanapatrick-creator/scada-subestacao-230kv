using System.Globalization;
using System.Numerics;
using GOOSE_Subscriber.Protocol;

namespace GOOSE_Subscriber.Processing;

/// <summary>
/// Converte os valores GOOSE decodificados em indicações legíveis para o SCADA.
/// Para Dbpos (IEC 61850), os estados são:
/// 0 / "00" = INTERMEDIÁRIO, 1 / "01" = ABERTO, 2 / "10" = FECHADO, 3 / "11" = INVÁLIDO.
/// </summary>
public static class GooseSignalMapper
{
    public static string Map(string subscriptionName, GoosePacket packet)
    {
        ArgumentNullException.ThrowIfNull(packet);

        if (packet.AllData.Count == 0)
            return $"{subscriptionName}: sem dados.";

        if (subscriptionName == "gcb89BP")
            return MapDisconnector("89BP", packet.AllData[0]);

        if (subscriptionName == "gcb89T1")
            return MapDisconnector("89T1", packet.AllData[0]);

        if (subscriptionName != "gcb01")
            return $"{subscriptionName}: não mapeado.";

        if (packet.AllData.Count != 9)
            return $"dsBay: quantidade inválida de membros ({packet.AllData.Count}/9).";

        var v = packet.AllData;

        return string.Join(" | ", new[]
        {
            $"52L1: {MapDbpos(v[0])}",
            $"52L2: {MapDbpos(v[1])}",
            $"89BP: {MapDbpos(v[2])}",
            $"89T1: {MapDbpos(v[3])}",
            $"Frequência: {MapNumber(v[4])} Hz",
            $"Tensão: {MapNumber(v[5])} kV",
            $"Corrente: {MapNumber(v[6])} A",
            $"81U: {MapBoolean(v[7])}",
            $"81O: {MapBoolean(v[8])}"
        });
    }

    private static string MapDbpos(GooseDataValue value)
    {
        if (value.Value is null)
            return "INVÁLIDO (sem valor)";

        // 1. Avalia representações textuais antes da conversão numérica para evitar
        // que sequências de bits como "10" sejam interpretadas como decimal 10.
        if (value.Value is string rawText)
            return MapDbposText(rawText);

        // 2. Avalia tipos numéricos .NET (INTEGER / ENUM / UNSIGNED).
        if (TryGetInteger(value.Value, out BigInteger numeric))
            return MapDbposInteger(numeric);

        // 3. Avalia arrays de bytes sem assumir codificação BER BIT STRING implícita.
        if (value.Value is byte[] bytes)
            return MapDbposBytes(bytes);

        return $"INVÁLIDO ({value.Value})";
    }

    private static string MapDbposText(string rawText)
    {
        string normalized = rawText.Trim().Replace(" ", string.Empty);

        if (normalized.StartsWith("0b", StringComparison.OrdinalIgnoreCase))
            normalized = normalized[2..];
        else if (normalized.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
            normalized = normalized[2..];

        return normalized switch
        {
            "00" => "INTERMEDIÁRIO",
            "01" => "ABERTO",
            "10" => "FECHADO",
            "11" => "INVÁLIDO",
            _ => $"INVÁLIDO ({rawText.Trim()})"
        };
    }

    private static string MapDbposBytes(byte[] bytes)
    {
        if (bytes.Length == 0)
            return "INVÁLIDO (bytes vazios)";

        // Aceita apenas byte único com valor direto 0, 1, 2 ou 3; outros formatos
        // (ex.: BIT STRING BER com bits de preenchimento) são sinalizados como inválidos.
        if (bytes.Length == 1 && bytes[0] <= 3)
            return MapDbposInteger(bytes[0]);

        return $"INVÁLIDO (bytes: {Convert.ToHexString(bytes)})";
    }

    private static string MapDbposInteger(BigInteger value)
    {
        if (value == BigInteger.Zero)
            return "INTERMEDIÁRIO";

        if (value == BigInteger.One)
            return "ABERTO";

        if (value == 2)
            return "FECHADO";

        if (value == 3)
            return "INVÁLIDO";

        return $"INVÁLIDO ({value.ToString(CultureInfo.InvariantCulture)})";
    }

    private static bool TryGetInteger(object value, out BigInteger result)
    {
        switch (value)
        {
            case BigInteger big:
                result = big;
                return true;
            case byte n:
                result = n;
                return true;
            case sbyte n:
                result = n;
                return true;
            case short n:
                result = n;
                return true;
            case ushort n:
                result = n;
                return true;
            case int n:
                result = n;
                return true;
            case uint n:
                result = n;
                return true;
            case long n:
                result = n;
                return true;
            case ulong n:
                result = n;
                return true;
            default:
                result = BigInteger.Zero;
                return false;
        }
    }

    private static string MapNumber(GooseDataValue value)
    {
        if (value.Value is null)
            return "INVÁLIDO";

        if (value.Value is IFormattable number)
            return number.ToString(null, CultureInfo.InvariantCulture) ?? "INVÁLIDO";

        return "INVÁLIDO";
    }

    private static string MapBoolean(GooseDataValue value)
    {
        return value.Value switch
        {
            bool b => b ? "ATUADA" : "NORMAL",
            byte n when n == 0 => "NORMAL",
            byte n when n == 1 => "ATUADA",
            BigInteger n when n == BigInteger.Zero => "NORMAL",
            BigInteger n when n == BigInteger.One => "ATUADA",
            _ => "INVÁLIDO"
        };
    }

    private static string MapDisconnector(string equipment, GooseDataValue value)
    {
        return $"{equipment}: {MapDbpos(value)}";
    }
}