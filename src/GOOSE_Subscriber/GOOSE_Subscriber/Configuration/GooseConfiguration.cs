using System.Text.Json;
using GOOSE_Subscriber.Validation;

namespace GOOSE_Subscriber.Configuration;

public sealed class GooseConfiguration
{
    public List<GooseSubscription> Subscriptions { get; set; } = new();

    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNameCaseInsensitive = true,
        WriteIndented = true
    };

    public static GooseConfiguration Load(string path)
    {
        if (!File.Exists(path))
            throw new FileNotFoundException(
                "Arquivo de configuração GOOSE não encontrado.", path);

        string json = File.ReadAllText(path);

        return JsonSerializer.Deserialize<GooseConfiguration>(
            json, Options)
            ?? throw new InvalidDataException(
                "Configuração GOOSE inválida.");
    }

    public void Save(string path)
    {
        string? directory = Path.GetDirectoryName(path);

        if (!string.IsNullOrWhiteSpace(directory))
            Directory.CreateDirectory(directory);

        string json = JsonSerializer.Serialize(this, Options);
        File.WriteAllText(path, json);
    }
}
