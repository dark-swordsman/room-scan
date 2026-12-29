# Shared room position: guide

Lets other programs on the PC know where your real room is, and what is in it. The message format is in [ROOM-FORMAT.md](ROOM-FORMAT.md). Needs only Python 3.

## Parts

| Part | What it does |
|---|---|
| `python3 -m shared.server` | Holds the position and the named things. Run by the user service `room-reference` |
| `recorder.py` | Tells the service about each Find my room, each correction by hand, and whether the headset app still runs. Without the service it works as before |
| `python3 -m shared.client` | Look and edit from a terminal |
| `python3 -m shared.zones` | Trigger zones: switch WayVR sets, start and stop programs, run scripts. Only logs until you turn it on. [TRIGGERS.md](TRIGGERS.md) |
| `python3 -m shared.screens` | Screen zones: your monitors at fixed places while you are inside. Needs our WayVR. [SCREENS.md](SCREENS.md) |
| `python3 -m shared.mocap` | Records head, hands, trackers and buttons, or passes them on live. [MOCAP.md](MOCAP.md) |
| `python3 -m shared.wayvr_pin` | Prototype: WayVR windows on real things |
| `examples/read_room.py` | Example to copy into your own program |

## Turn on and off

    cp systemd/room-reference.service ~/.config/systemd/user/     # change the path in it if you cloned elsewhere
    systemctl --user daemon-reload && systemctl --user enable --now room-reference
    systemctl --user restart room-scan-recorder                   # so the recorder uses the new code

Off: `systemctl --user disable --now room-reference`. Everything it stores is in `room/position.json` and `room/shared/`.

Positions for PC programs (`openxr_stage`) also need the library of the running VR server. Add to `ExecStart`:

    --openxr ~/.local/share/flatpak/app/io.github.wivrn.wivrn/current/active/files/lib/wivrn/libmonado_wivrn.so

(systemd wants `%h` instead of `~`). If you changed the height setting in the headset app, add `--height-offset` with that number in metres: piano11 does not report it.

## Does it work?

`python3 -m shared.client status` shows the state. After Find my room it should say `known`; after closing the headset app `stale` within about 5 seconds.
- "No such file or directory": the service isn't running. `journalctl --user -u room-reference`.
- Stays `unknown` after a find: `journalctl --user -u room-scan-recorder` for "not shared".
- `known` but no `openxr_stage`: no VR session on the PC, or the wrong library.

## Name things

Touch corners with the check point tool in the headset (Debug > Touch points), after Find my room or right after saving the room. The last touch of each number counts. Then:

    python3 -m shared.client rect monitor-left "Left monitor" 1 2 3     # top left, top right, bottom left, seen from the front
    python3 -m shared.client zone seat "Racing seat" 4 0.8 0.8          # around point 4, 0.8 x 0.8 m
    python3 -m shared.client remove seat

They belong to the saved room. Saving a new room starts with an empty list; the old one stays in `room/shared/`.

The boxes of the headset app (piano12 or later) appear by themselves after Find my room, as `box-<name>` with `source: "wivrn-piano"`: those of the layout in use, replaced when they change. `shown` says if the box is switched on, `surface` holds the marked area without the extra space. The other way, Boxes > Boxes from the PC in the headset adds each `rect` as a box, once.

## WayVR windows on real things

WayVR 26.8 has no command to place a window, and reads its saved layout only when it starts. Three ways:

| | `align` | `live` | `file` |
|---|---|---|---|
| WayVR | normal | with a small patch | normal |
| How | Moves the PC's STAGE space onto the room after each find. Windows set to "Static" in WayVR then fit again, in all its saved sets | Places single windows, also in the sets that are hidden | Writes a saved layout, then WayVR must restart |
| Side effect | Games that use the STAGE space shift once too, like recentering | None on games | WayVR closes for a second or more, and programs started inside it close |
| Swap layouts without a restart | Yes, with WayVR's own sets | Yes | No |

    python3 -m shared.wayvr_pin align <libmonado>
    python3 -m shared.wayvr_pin live <wayvrctl> DP-1=monitor-left
    python3 -m shared.wayvr_pin file <copy of zz-saved-state.json5> DP-1=monitor-left

`align` puts the space at the room's own origin. Add a point with the id `home` to choose another place and direction. After dragging the space, windows in a set you then switch to are off until the next find. WayVR's "reset playspace" undoes the alignment.

## How the coordinates connect

- The headset app sends poses in the headset's STAGE space, plus the height setting.
- The PC's server uses them as its root space. PC programs see its STAGE space, which starts out equal and moves when the space is dragged or reset (WayVR, or anything using libmonado).
- Recentering with the headset's button only moves the PC's LOCAL spaces, not STAGE.
- If the headset itself moves its STAGE space, everything on the PC shifts and nobody is told. piano11 does not report that either, so the position stays `known` while being wrong. Newer versions can log `scanspace changed`, which makes it stale at once.

## Test

    python3 -m unittest tests.test_shared            # made-up positions and a pretend headset, 15 seconds
    python3 -m tests.openxr_check <libmonado>        # against a test Monado; refuses to run on your own session
