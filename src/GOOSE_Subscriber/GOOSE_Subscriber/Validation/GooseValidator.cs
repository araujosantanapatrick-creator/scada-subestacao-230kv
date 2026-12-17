using GOOSE_Subscriber.Protocol;

namespace GOOSE_Subscriber.Validation;

public sealed class GooseValidator
{
    private readonly List<GooseSubscription> _subscriptions;

    public GooseValidator(IEnumerable<GooseSubscription> subscriptions)
    {
        _subscriptions = subscriptions.ToList();
    }

    public bool TryValidate(
        GoosePacket packet,
        out GooseSubscription? matched,
        out string reason)
    {
        matched = null;
        reason = "Nenhuma assinatura correspondente.";

        foreach (var subscription in _subscriptions)
        {
            if (subscription.Matches(packet))
            {
                matched = subscription;
                reason = "Mensagem aceita.";
                return true;
            }
        }

        return false;
    }

    public IReadOnlyList<GooseSubscription> Subscriptions =>
        _subscriptions.AsReadOnly();
}
