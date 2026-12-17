using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using GOOSE_Subscriber.Protocol;
using GOOSE_Subscriber.Processing;
using GOOSE_Subscriber.Validation;

namespace GOOSE_Subscriber.Communication;

public sealed class UdpEventPublisher : IDisposable
{
    private readonly UdpClient _client = new();
    private readonly string _host;
    private readonly int _port;

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase
    };

    public UdpEventPublisher(string host, int port)
    {
        _host = host;
        _port = port;
    }

    public void Publish(
        GoosePacket packet,
        GooseSubscription subscription,
        GooseQualityResult quality,
        bool changed,
        string interpretation)
    {
        var payload = new
        {
            protocol = "GOOSE",
            gocbRef = packet.GoCbRef,
            goID = packet.GoId,
            dataSet = packet.DataSet,
            appId = packet.AppId,
            stNum = packet.StNum,
            sqNum = packet.SqNum,
            test = packet.Simulation,
            changed,
            values = string.Join(" | ", packet.AllData.Select(FormatValue)),
            valuesStructured = packet.AllData.Select(ToStructuredValue),
            timestamp = packet.ReceivedAt.ToString("O"),
            quality = quality.Status.ToString(),
            simulation = packet.Simulation,
            ndsCom = packet.NdsCom,
            confRev = packet.ConfRev,
            timeAllowedToLive = packet.TimeAllowedToLive,
            sourceMac = packet.SourceMac,
            destinationMac = packet.DestinationMac,
            subscriptionName = subscription.Name,
            interpretation
        };

        string json = JsonSerializer.Serialize(payload, JsonOptions);
        byte[] data = Encoding.UTF8.GetBytes(json);
        _client.Send(data, data.Length, _host, _port);
    }

    private static object ToStructuredValue(GooseDataValue item)
    {
        return new
        {
            tag = item.BerTag,
            dataType = item.DataType,
            value = NormalizeValue(item.Value),
            children = item.Children.Select(ToStructuredValue)
        };
    }

    private static object? NormalizeValue(object? value)
    {
        return value is byte[] bytes
            ? Convert.ToHexString(bytes)
            : value;
    }

    private static string FormatValue(GooseDataValue item)
    {
        if (item.Children.Count > 0)
            return string.Join(", ", item.Children.Select(FormatValue));

        string value = item.Value switch
        {
            byte[] bytes => Convert.ToHexString(bytes),
            null => "null",
            _ => item.Value.ToString() ?? "null"
        };

        return $"{item.DataType}={value}";
    }

    public void Dispose()
    {
        _client.Dispose();
    }
}