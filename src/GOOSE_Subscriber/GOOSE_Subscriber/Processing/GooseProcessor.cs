using GOOSE_Subscriber.Protocol;
using GOOSE_Subscriber.Validation;

namespace GOOSE_Subscriber.Processing;

public sealed class GooseProcessor
{
    private readonly GooseValidator _validator;
    private readonly StateManager _stateManager;
    private readonly QualityManager _qualityManager;

    public event Action<GoosePacket, GooseSubscription, GooseStateResult, GooseQualityResult>? MessageProcessed;
    public event Action<string>? Diagnostic;

    public GooseProcessor(IEnumerable<GooseSubscription> subscriptions)
    {
        _validator = new GooseValidator(subscriptions);
        _stateManager = new StateManager();
        _qualityManager = new QualityManager();
    }

    public bool ProcessFrame(byte[] frameData)
    {
        if (!EthernetFrame.TryParse(frameData, out EthernetFrame? ethernet) || ethernet == null)
        {
            Diagnostic?.Invoke("Quadro Ethernet inválido.");
            return false;
        }

        if (ethernet.EtherType != 0x88B8)
            return false;

        if (!GooseDecoder.TryDecode(frameData, ethernet, out GoosePacket? packet) || packet == null)
        {
            Diagnostic?.Invoke("Falha na decodificação GOOSE.");
            return false;
        }

        if (packet.AllData.Count == 1 && packet.AllData[0].Value is byte[] rawData)
        {
            if (!GooseDataDecoder.TryDecode(rawData, out var decodedValues))
            {
                Diagnostic?.Invoke("Falha na decodificação allData.");
                return false;
            }

            packet.AllData = decodedValues;
        }

        if (!_validator.TryValidate(packet, out GooseSubscription? subscription, out string reason))
        {
            Diagnostic?.Invoke(
                $"GOOSE rejeitado: {reason} | " +
                $"APPID=0x{packet.AppId:X4} | " +
                $"MAC={packet.DestinationMac} | " +
                $"GoCBRef='{packet.GoCbRef}' | " +
                $"DataSet='{packet.DataSet}' | " +
                $"GoID='{packet.GoId}' | " +
                $"ConfRev={packet.ConfRev} | " +
                $"Entries={packet.NumDatSetEntries}");
            return false;
        }

        if (subscription == null)
            return false;

        GooseStateResult state = _stateManager.Process(packet);
        GooseQualityResult quality = _qualityManager.Update(packet);
        MessageProcessed?.Invoke(packet, subscription, state, quality);
        return true;
    }

    public IReadOnlyList<GooseQualityResult> CheckTimeouts()
    {
        return _qualityManager.CheckTimeouts();
    }
}
