
using System.Text;
using System.Net.NetworkInformation;
using SharpPcap;
using GOOSE_Subscriber.Capture;
using GOOSE_Subscriber.Configuration;
using GOOSE_Subscriber.Logging;
using GOOSE_Subscriber.Processing;
using GOOSE_Subscriber.Communication;
using GOOSE_Subscriber.Validation;

Console.OutputEncoding = new UTF8Encoding(false);
Console.InputEncoding = new UTF8Encoding(false);

string configPath = Path.Combine(
    AppContext.BaseDirectory,
    "Configuration",
    "goose-config.json");

GooseConfiguration configuration =
    GooseConfiguration.Load(configPath);

bool integratedMode = args.Length >= 8;

if (integratedMode)
{
    string requestedInterface = args[0];
    string gocbRef = args[1];
    string appIdText = args[2];
    string destinationMac = args[3];
    string goId = args[4];
    string dataSet = args[5];
    string udpHost = args[6];

    if (!int.TryParse(args[7], out int udpPort) ||
        udpPort < 1 || udpPort > 65535)
    {
        Console.WriteLine("Porta UDP inválida.");
        return;
    }

    bool captureOwnFrames = args.Skip(8).Any(
        a => a.Equals("--capture-own",
            StringComparison.OrdinalIgnoreCase));

    ushort? appIdFilter = null;

    if (!string.IsNullOrWhiteSpace(appIdText) &&
        !appIdText.Equals("any", StringComparison.OrdinalIgnoreCase))
    {
        if (!ushort.TryParse(appIdText, out ushort parsedAppId))
        {
            Console.WriteLine("APPID inválido.");
            return;
        }

        appIdFilter = parsedAppId;
    }

    bool filterMac =
        !string.IsNullOrWhiteSpace(destinationMac) &&
        !destinationMac.Equals("any", StringComparison.OrdinalIgnoreCase);

    bool filterGoCb =
        !string.IsNullOrWhiteSpace(gocbRef) &&
        !gocbRef.Equals("any", StringComparison.OrdinalIgnoreCase);

    bool filterGoId =
        !string.IsNullOrWhiteSpace(goId) &&
        !goId.Equals("any", StringComparison.OrdinalIgnoreCase);

    bool filterDataSet =
        !string.IsNullOrWhiteSpace(dataSet) &&
        !dataSet.Equals("any", StringComparison.OrdinalIgnoreCase);

    int selected = 0;

    foreach (GooseSubscription subscription in configuration.Subscriptions)
    {
        bool match =
            (!filterGoCb ||
             string.Equals(subscription.GoCbRef, gocbRef,
                 StringComparison.OrdinalIgnoreCase)) &&

            (!appIdFilter.HasValue ||
             subscription.AppId == appIdFilter.Value) &&

            (!filterMac ||
             NormalizeMac(subscription.DestinationMac) ==
             NormalizeMac(destinationMac)) &&

            (!filterDataSet ||
             string.Equals(subscription.DataSet, dataSet,
                 StringComparison.OrdinalIgnoreCase)) &&

            (!filterGoId ||
             string.IsNullOrWhiteSpace(subscription.GoId) ||
             string.Equals(subscription.GoId, goId,
                 StringComparison.OrdinalIgnoreCase));

        subscription.Enabled = match;

        if (match)
        {
            selected++;

            if (filterGoId && string.IsNullOrWhiteSpace(subscription.GoId))
                subscription.GoId = goId;
        }
    }

    if (selected == 0)
    {
        Console.WriteLine("Nenhuma assinatura corresponde aos filtros.");
        return;
    }

    Console.WriteLine($"Assinaturas GOOSE habilitadas: {selected}");
    Console.WriteLine($"Capturar quadros próprios: {(captureOwnFrames ? "SIM" : "NÃO")}");

    RunCapture(
        configuration,
        requestedInterface,
        udpHost,
        udpPort,
        captureOwnFrames);

    return;
}

RunCapture(
    configuration,
    null,
    "127.0.0.1",
    50104,
    false);

static string NormalizeMac(string? mac)
{
    return new string((mac ?? "")
        .Where(char.IsLetterOrDigit)
        .Select(char.ToUpperInvariant)
        .ToArray());
}

static string GetDeviceMac(ICaptureDevice device)
{
    try
    {
        string deviceName = device.Name ?? string.Empty;
        string deviceDescription = device.Description ?? string.Empty;

        NetworkInterface? networkInterface =
            NetworkInterface.GetAllNetworkInterfaces()
                .FirstOrDefault(n =>
                    deviceName.Contains(n.Id,
                        StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(n.Description, deviceDescription,
                        StringComparison.OrdinalIgnoreCase));

        byte[]? macBytes =
            networkInterface?.GetPhysicalAddress().GetAddressBytes();

        if (macBytes == null || macBytes.Length != 6)
            return string.Empty;

        return string.Join("-",
            macBytes.Select(b => b.ToString("X2")));
    }
    catch
    {
        return string.Empty;
    }
}

static void RunCapture(
    GooseConfiguration configuration,
    string? requestedInterface,
    string udpHost,
    int udpPort,
    bool captureOwnFrames)
{
    if (requestedInterface != null &&
        string.IsNullOrWhiteSpace(requestedInterface))
    {
        Console.WriteLine("Selecione uma interface de rede no SCADA.");
        return;
    }

    var logger = new GooseEventLogger();
    var processor = new GooseProcessor(configuration.Subscriptions);

    using var publisher = new UdpEventPublisher(udpHost, udpPort);

    processor.Diagnostic += message => logger.Warning(message);

    processor.MessageProcessed += (packet, subscription, state, quality) =>
    {
        string interpretation =
            GooseSignalMapper.Map(subscription.Name, packet);

        logger.GooseReceived(
            packet.GoCbRef,
            packet.StNum,
            packet.SqNum);

        if (state.Event == GooseStateEvent.StateChanged)
            logger.StateChanged(packet.GoCbRef, packet.StNum);

        logger.Info(
            $"Assinatura: {subscription.Name} | " +
            $"Qualidade: {quality.Status} | " +
            $"APPID: 0x{packet.AppId:X4}");

        logger.Info($"  INTERPRETAÇÃO: {interpretation}");

        logger.Info(
            $"  StNum: {packet.StNum} | SqNum: {packet.SqNum}");

        try
        {
            publisher.Publish(
                packet,
                subscription,
                quality,
                state.Event == GooseStateEvent.StateChanged,
                interpretation);
        }
        catch (Exception ex)
        {
            logger.Warning($"Falha no envio UDP: {ex.Message}");
        }
    };

    var device = requestedInterface == null
        ? NetworkAdapterManager.SelectAdapter()
        : NetworkAdapterManager.SelectAdapter(requestedInterface);

    if (device == null)
        return;

    string localMac = GetDeviceMac(device);

    if (string.IsNullOrWhiteSpace(localMac))
    {
        logger.Warning(
            "Não foi possível identificar o MAC da interface selecionada. " +
            "A filtragem de quadros próprios não poderá ser aplicada.");
    }
    else
    {
        logger.Info($"MAC local da interface: {localMac}");
    }

    var capture = new GooseCapture(
        device,
        processor,
        localMac,
        () => captureOwnFrames);

    Console.CancelKeyPress += (_, e) =>
    {
        e.Cancel = true;
        capture.Stop();
        Environment.Exit(0);
    };

    Console.WriteLine($"\nDestino UDP: {udpHost}:{udpPort}");

    capture.Start();

    if (requestedInterface == null)
    {
        Console.WriteLine("\nPressione ENTER para encerrar.");
        Console.ReadLine();
        capture.Stop();
    }
    else
    {
        Thread.Sleep(Timeout.Infinite);
    }
}
