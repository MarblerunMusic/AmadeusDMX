// Words shown with L(value), where the value comes from the engine or a list: named here with Key so
// StringsTests knows the app still says them.
using static AmadeusKit.Strings;

namespace AmadeusKit;

static class LookedUpWords
{
    /// Lighting choices (the section lighting editor).
    static readonly string[] Choices =
    [
        Key("warm"), Key("cool"), Key("neon"), Key("fire"), Key("ice"), Key("sunset"),
        Key("ocean"), Key("ultraviolet"), Key("emerald"), Key("aurora"), Key("crimson"), Key("citrus"),
        Key("candy"), Key("miami"), Key("royal"), Key("rose"), Key("tungsten"), Key("contrast"),
        Key("gold"), Key("disco"), Key("rave"), Key("fiesta"), Key("tropical"), Key("lagos"),
        Key("jozi"), Key("toxic"), Key("stage"), Key("prydz"), Key("prydz_blue"), Key("prydz_green"),
        Key("steady"), Key("rise"), Key("impact"), Key("dim"), Key("fade"), Key("sides"),
        Key("none"), Key("pulse"), Key("color_pop"), Key("chase"), Key("alternate"), Key("sparkle"),
        Key("run"), Key("melody"), Key("flick"), Key("beat"), Key("strobe"), Key("hammer"),
        Key("random"), Key("accents"), Key("breathe"), Key("still"), Key("sweep"), Key("nod"),
        Key("circle"), Key("figure8"), Key("step_on_beat"), Key("bounce"), Key("swing"), Key("sway"),
        Key("ballyhoo"), Key("twister"), Key("tilt_wave"), Key("bed"), Key("pendulum"), Key("spiral"),
        Key("knot"), Key("scissor"), Key("zigzag"), Key("pour"), Key("interleave"), Key("sync"),
        Key("mirror"), Key("wave"), Key("fan"), Key("focus"), Key("cross"), Key("crowd"),
        Key("sky"), Key("base"), Key("accent"), Key("cycle"), Key("wave_accent"), Key("kick"),
        Key("backbeat"), Key("dembow"), Key("cumbia"), Key("afro"), Key("log"), Key("drums"),
        Key("dubstep"), Key("hats"), Key("bars"), Key("eighths"), Key("sixteenths"), Key("roll"),
        Key("lead"), Key("synth"), Key("same"), Key("auto"), Key("flow"), Key("flow_fast"),
        Key("gobo"), Key("gobo_shake"), Key("gobo_spin"), Key("gobo_rotate"), Key("prism"), Key("prism_spin"),
        Key("frost"), Key("dots"), Key("shapes"), Key("rings"), Key("curves"), Key("unison"),
        Key("per_group"), Key("split"), Key("solo"), Key("individual"), Key("inner_outer"), Key("high_low"),
        Key("featured"), Key("low"), Key("medium"), Key("light"), Key("heavy"), Key("burst"),
        Key("whole"), Key("fall"), Key("out"), Key("in"), Key("halves"), Key("comet"),
        Key("scatter"), Key("dark"),
    ];

    /// Headings and messages passed on as plain strings.
    static readonly string[] Messages =
    [
        Key("PARs"),
        Key("The displayed form changed. Reopen the song and try again."),
        Key("Select sections."),
        Key("Choose a section type first."),
        Key("Select at least two adjacent sections."),
        Key("Select adjacent sections to merge."),
        Key("Sections are not adjacent."),
        Key("Choose section types before moving this boundary."),
    ];
}
