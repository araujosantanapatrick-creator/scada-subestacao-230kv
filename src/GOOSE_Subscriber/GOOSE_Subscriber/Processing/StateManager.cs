using GOOSE_Subscriber.Protocol;

namespace GOOSE_Subscriber.Processing;

public enum GooseStateEvent
{
    FirstMessage,
    StateChanged,
    Retransmission,
    Duplicate,
    SequenceGap,
    InvalidSequence
}

public sealed record GooseStateResult(
    GooseStateEvent Event,
    uint PreviousStNum,
    uint CurrentStNum,
    uint PreviousSqNum,
    uint CurrentSqNum,
    string GoCbRef);

public sealed class StateManager
{
    private sealed class PublicationState
    {
        public uint StNum { get; set; }
        public uint SqNum { get; set; }
        public bool Initialized { get; set; }
    }

    private readonly Dictionary<string, PublicationState> _states = new();

    public GooseStateResult Process(GoosePacket packet)
    {
        string key = packet.GoCbRef;

        if (!_states.TryGetValue(key, out var state))
        {
            state = new PublicationState
            {
                StNum = packet.StNum,
                SqNum = packet.SqNum,
                Initialized = true
            };

            _states[key] = state;

            return Result(
                GooseStateEvent.FirstMessage, 0, packet, key);
        }

        uint previousSt = state.StNum;
        uint previousSq = state.SqNum;

        if (packet.StNum == state.StNum)
        {
            if (packet.SqNum == state.SqNum)
                return Result(
                    GooseStateEvent.Duplicate,
                    previousSt, previousSq, packet, key);

            if (packet.SqNum < state.SqNum)
                return Result(
                    GooseStateEvent.InvalidSequence,
                    previousSt, previousSq, packet, key);

            if (packet.SqNum > state.SqNum + 1)
            {
                state.SqNum = packet.SqNum;

                return Result(
                    GooseStateEvent.SequenceGap,
                    previousSt, previousSq, packet, key);
            }

            state.SqNum = packet.SqNum;

            return Result(
                GooseStateEvent.Retransmission,
                previousSt, previousSq, packet, key);
        }

        if (packet.StNum > state.StNum)
        {
            state.StNum = packet.StNum;
            state.SqNum = packet.SqNum;

            return Result(
                GooseStateEvent.StateChanged,
                previousSt, previousSq, packet, key);
        }

        return Result(
            GooseStateEvent.InvalidSequence,
            previousSt, previousSq, packet, key);
    }

    private static GooseStateResult Result(
        GooseStateEvent eventType,
        uint previousSt,
        GoosePacket packet,
        string key)
    {
        return Result(
            eventType, previousSt, 0, packet, key);
    }

    private static GooseStateResult Result(
        GooseStateEvent eventType,
        uint previousSt,
        uint previousSq,
        GoosePacket packet,
        string key)
    {
        return new GooseStateResult(
            eventType,
            previousSt,
            packet.StNum,
            previousSq,
            packet.SqNum,
            key);
    }
}
