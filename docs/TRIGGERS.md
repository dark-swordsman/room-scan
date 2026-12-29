# Trigger zones

Something happens when your head or a hand enters, leaves or stays in a part of the room: switch to another WayVR set, start or stop a program, run a script, or tell another program. As shipped it **only writes to a log**.

For monitors that appear where you stand, use [screen zones](SCREENS.md) instead: they are set up in the headset.

## Set up

1. The [shared room service](SHARED-ROOM.md) must run and know the PC's space (its `--openxr` option). Use Find my room in the headset.
2. Make a zone. Touch check points in the headset (Debug > Touch points), then one of:

       python3 -m shared.client zone-around seat "Racing seat" 4 5 6 7     # around those points, 20 cm larger
       python3 -m shared.client zone seat "Racing seat" 4 0.8 0.8          # 0.8 x 0.8 m around point 4
       python3 -m shared.client zone-box desk "Desk" box-desk 0.2          # a box from the headset, 20 cm larger

   A trigger can also name a box directly (`box-piano`). It then follows the box when you move it.
3. `mkdir -p ~/.config/room-scan && cp examples/triggers.toml ~/.config/room-scan/`, then edit it. All settings are explained in it.
4. `python3 -m shared.zones test` checks the file and says what each trigger would do.
5. `python3 -m shared.zones` in a terminal, walk around, and watch it say `would_do`.
6. Happy with it? `enabled = true` in the file. It is read again by itself.

Run it in the background: `cp systemd/room-triggers.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now room-triggers`. Off: `systemctl --user disable --now room-triggers`. Off for a moment: `enabled = false`.

Try one action without walking: `python3 -m shared.zones test seat enter --do`.

## When it does nothing on purpose

- The room's position is unknown or stale, or no stream is running.
- You were already inside when it started, when the file changed, after Find my room, or after more than 10 seconds without a position. Leaving then does count.
- The file has a mistake. Nothing at all is done until it is fixed.
- The trigger is in its cooldown.

A zone counts as entered after 1 second inside and left after half a second more than 15 cm outside. Change that per zone with `enter_after`, `leave_after` and `margin` ([format](ROOM-FORMAT.md)). Height is ignored unless the zone has `"ignore_height": false`, which you want for hands: write the zone to a file and use `python3 -m shared.client put FILE`.

`hand` means either hand and counts as one: it is left when both are out.

## Actions

| | |
|---|---|
| `switch_set = 2` | WayVR's set 2, 0 hides all. Waits until WayVR has read it |
| `start = [...]`, `name = "x"` | Starts a program as the user service `room-trigger-x`. Not twice. It keeps running when this program restarts |
| `stop = "x"` | Ends that service and everything in it. Programs you started yourself are never touched |
| `script = [...]` | Runs your own program with `ROOM_ZONE`, `ROOM_ZONE_NAME`, `ROOM_EVENT`, `ROOM_WHO`, `ROOM_TRIGGER` |
| `event = "x"` | To programs following the [room service](ROOM-FORMAT.md), see `python3 -m shared.client events` |

Steam games: `start = ["steam", "steam://rungameid/..."]` works, but `stop` can't end them if Steam was already running, because Steam starts the game, not we.

## Safety

- What may run is only in your file. Nothing sent to the room service can add or change an action. The file is refused if other users can write to it.
- No shell is involved, so `$`, `*` and quotes have no special meaning.
- Programs running as you can move zones through the room service, and so set off actions *you* allowed. Zone names come from there too: treat `ROOM_ZONE_NAME` in scripts as text from outside, always in quotes.

## When something is wrong

The log is `room/zones.log`; with the service also `journalctl --user -u room-triggers`.
- `problem`: a mistake in the file, with what to change.
- No events at all: `python3 -m shared.zones test` also shows the zones and the room position. "not in the PC space" means the room service needs `--openxr`.
- Head only, and nothing happens: `tracking = "wayvr"` needs WayVR running. `openxr` doesn't.
- A program doesn't start: `systemctl --user status room-trigger-NAME`.
