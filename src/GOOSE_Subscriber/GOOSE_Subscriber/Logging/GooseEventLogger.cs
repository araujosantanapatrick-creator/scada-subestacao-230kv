using System.Text;

namespace GOOSE_Subscriber.Logging;

public sealed class GooseEventLogger
{
    private readonly object _lock = new();
    private readonly string _logPath;

    public GooseEventLogger(string? logDirectory = null)
    {
        string directory = logDirectory ??
            Path.Combine(AppContext.BaseDirectory, "Logs");

        Directory.CreateDirectory(directory);

        _logPath = Path.Combine(
            directory,
            $"GOOSE_{DateTime.Now:yyyyMMdd}.log");
    }

    public void Log(string category, string message)
    {
        string entry =
            $"[{DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss.fff zzz}] " +
            $"[{category}] {message}";

        lock (_lock)
        {
            File.AppendAllText(
                _logPath,
                entry + Environment.NewLine,
                Encoding.UTF8);
        }

        Console.WriteLine(entry);
    }

    public void Info(string message) =>
        Log("INFO", message);

    public void Warning(string message) =>
        Log("WARNING", message);

    public void Error(string message) =>
        Log("ERROR", message);

    public void GooseReceived(string goCbRef, uint stNum, uint sqNum) =>
        Log("GOOSE", $"{goCbRef} | StNum={stNum} | SqNum={sqNum}");

    public void StateChanged(string goCbRef, uint stNum) =>
        Log("STATE", $"{goCbRef} | Novo StNum={stNum}");

    public void SubscriptionRejected(string reason) =>
        Log("REJECTED", reason);

    public void Timeout(string goCbRef) =>
        Log("TIMEOUT", $"{goCbRef} | Publicação expirada");
}
