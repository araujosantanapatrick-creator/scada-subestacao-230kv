using SharpPcap;
using GOOSE_Subscriber.Processing;

namespace GOOSE_Subscriber.Capture;

public sealed class GooseCapture
{
    private readonly ICaptureDevice _device;
    private readonly GooseProcessor _processor;
    private readonly Func<bool> _captureOwnFrames;
    private readonly string _localMac;

    public GooseCapture(
        ICaptureDevice device,
        GooseProcessor processor,
        string localMac,
        Func<bool> captureOwnFrames)
    {
        _device = device;
        _processor = processor;
        _localMac = NormalizeMac(localMac);
        _captureOwnFrames = captureOwnFrames;
    }

    public void Start()
    {
        _device.OnPacketArrival += (_, e) =>
        {
            try
            {
                byte[] frame = e.GetPacket().Data;
                _processor.ProcessFrame(frame);
            }
            catch (Exception ex)
            {
                Console.WriteLine(
                    $"Erro no processamento: {ex.Message}");
            }
        };

        _device.Open(DeviceModes.Promiscuous | DeviceModes.NoCaptureLocal, 1000);

        Console.WriteLine($"Capturando em: {_device.Description}");
        Console.WriteLine(
            _captureOwnFrames()
                ? "Captura de quadros próprios habilitada."
                : "Captura de quadros próprios desabilitada.");

        _device.StartCapture();
    }

    private static string NormalizeMac(string? mac)
    {
        if (string.IsNullOrWhiteSpace(mac))
            return string.Empty;

        return string.Join(
            "-",
            mac.Split(new[] { '-', ':', '.' },
                StringSplitOptions.RemoveEmptyEntries)
                .Select(p => p.ToUpperInvariant().PadLeft(2, '0')));
    }

    public void Stop()
    {
        _device.StopCapture();
        _device.Close();
    }
}