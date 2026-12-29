# Screen zones

Your monitors appear at fixed places in the room while you stand in a zone, and your normal overlays come back when you leave it. You set it up in the headset, without the menus of WayVR.

## Use it

1. Stand where you want the screens. **Room > Screen zone where I am** makes a zone of 1.4 x 1.4 m around you. Change its size with Edit, like any other shape.
2. Press **Arrange** at the zone. All monitors appear in front of you, and the menu closes. Other WayVR windows, like whisper, can be switched on and placed, too. Grab them with the grip as usual in WayVR: move, turn, resize, or switch off those you don't want here. Each change is saved about half a second after you let go.
3. Back on the Room page, press **Finished**. That's all: from now on they show up when you walk in and go when you walk out.

**Arrange** again changes them later. So does WayVR's own edit mode while you are inside: what you change there is saved, too. Moves without either only last until you leave. **Forget their places** starts over. Switching the zone off keeps the places but shows nothing.

While you arrange, the screens stay even if you leave the zone. You count as inside after 0.4 seconds, and as outside after 0.8 seconds more than 20 cm from the zone. Several zones can each have their own screens.

Your saved WayVR layouts are never changed: the screens are in a temporary set that WayVR doesn't save. Things that follow your hand or head stay visible in it.

## Parts

| Part | What it does |
|---|---|
| Headset app (piano17 or later) | Makes the zones, has the buttons, shows the state |
| `recorder.py` | Passes zones and buttons on to the [room service](SHARED-ROOM.md), and the state back to the headset |
| `python3 -m shared.screens` | Checks five times a second where your head is and tells WayVR what to show |
| WayVR with the command `room-set` | Only in our own local copy so far. The normal WayVR can't do it, and the headset then says so |

The places are in `room/screens/<room>.json`, in coordinates of the room, so they stay right after the headset moves its coordinates.

## Turn on and off

    cp systemd/room-screens.service ~/.config/systemd/user/     # change the paths in it
    systemctl --user daemon-reload && systemctl --user enable --now room-screens

Off: `systemctl --user disable --now room-screens`. WayVR goes back to normal at once.

## When something is wrong

The page Room shows the state, and `journalctl --user -u room-screens` what happened.

| It says | What to do |
|---|---|
| The room's position isn't known | Use Find my room. Screens only show while the PC knows where the room is |
| WayVR is not running | Start it. The screens come by themselves |
| This WayVR cannot place screens | The running `wayvr` is the normal one, or `--wayvrctl` in the service belongs to another version |
| The screen helper on the PC is not running | `systemctl --user status room-screens room-reference room-scan-recorder` |

- A screen is missing: it was switched off while arranging. Arrange, then switch it on in WayVR's window list, or Forget their places.
- Turning WayVR's layout by hand while inside ends the zone until you leave and come back.
- After a new full scan, the places are only carried over if the old room was found in the same VR session. Otherwise press Arrange once more.

Tests: `.venv/bin/python -m unittest tests.test_screens`. With the real WayVR and simulated monitors: `room-test/sim/screens_sim.py` in our WayVR copy.
