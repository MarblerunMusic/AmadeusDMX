using System.Text.Json;

namespace AmadeusKit;

public sealed record PersistentOutputStatus(bool Enabled, string Mode, string Problem, string Output,
    RoomLightStatus? Room, string Token)
{
    public static PersistentOutputStatus From(JsonElement c) => new(
        J.Req(c, "enabled", J.Bool), J.Req(c, "mode", J.String), J.Req(c, "problem", J.String),
        J.Req(c, "output", J.String), J.Ref(c, "room", RoomLightStatus.From), J.Req(c, "token", J.String));
}
