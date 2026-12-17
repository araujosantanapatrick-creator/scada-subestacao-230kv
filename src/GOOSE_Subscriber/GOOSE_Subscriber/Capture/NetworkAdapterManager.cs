using SharpPcap;

namespace GOOSE_Subscriber.Capture;

public static class NetworkAdapterManager
{
    public static ICaptureDevice? SelectAdapter()
    {
        var devices = CaptureDeviceList.Instance;

        if (devices.Count == 0)
        {
            Console.WriteLine("Nenhuma interface Npcap encontrada.");
            return null;
        }

        Console.WriteLine("\nINTERFACES DE CAPTURA DISPONÍVEIS\n");

        for (int i = 0; i < devices.Count; i++)
            Console.WriteLine($"[{i}] {devices[i].Description}");

        Console.Write("\nSelecione o número da interface: ");

        if (!int.TryParse(Console.ReadLine(), out int index) ||
            index < 0 || index >= devices.Count)
        {
            Console.WriteLine("Seleção inválida.");
            return null;
        }

        ICaptureDevice selected = devices[index];

        Console.WriteLine($"\nInterface selecionada: {selected.Description}");

        return selected;
    }

    public static ICaptureDevice? SelectAdapter(string requestedInterface)
    {
        var devices = CaptureDeviceList.Instance;

        if (devices.Count == 0)
        {
            Console.WriteLine("Nenhuma interface Npcap encontrada.");
            return null;
        }

        if (string.IsNullOrWhiteSpace(requestedInterface) ||
            requestedInterface.Equals("auto", StringComparison.OrdinalIgnoreCase))
        {
            Console.WriteLine("Selecione uma interface Npcap na aba GOOSE Subscriber do SCADA.");
            return null;
        }

        ICaptureDevice? selected = devices.FirstOrDefault(device =>
            string.Equals(
                device.Description?.Trim(),
                requestedInterface.Trim(),
                StringComparison.OrdinalIgnoreCase));

        selected ??= devices.FirstOrDefault(device =>
            string.Equals(
                device.Name?.Trim(),
                requestedInterface.Trim(),
                StringComparison.OrdinalIgnoreCase));

        if (selected == null)
        {
            Console.WriteLine($"Interface não encontrada: {requestedInterface}");
            return null;
        }

        Console.WriteLine($"\nInterface selecionada: {selected.Description}");
        return selected;
    }
}
