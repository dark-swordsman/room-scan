# Motion recorder

Records head, controllers, body trackers and buttons from the running VR session, for Blender or other programs. It runs next to the game as a client without a picture: the game keeps the focus and nothing is drawn.

    python3 -m shared.xr list                  # what can be read right now
    python3 -m shared.mocap start              # record in the background
    python3 -m shared.mocap stop
    python3 -m shared.mocap status
    python3 -m shared.mocap info FILE

Recordings go to `/data/Videos/Mocap/` (`--folder` for another place), about 130 MB an hour with three devices and 240 with eleven. A recording ends when you stop it. If the headset goes to sleep, the VR server restarts or the room is lost, it waits and goes on. Only a nearly full disk (2 GB left) ends it early, with the file complete. It also starts before VR does.

| Option | |
|---|---|
| `--rate 60` | moments per second, up to 200 |
| `--hands` | also 26 joints per hand. Off by default because the headset is then asked to track hands |
| `--back-ms 50` | reads this far in the past, where positions are measured and not predicted. Larger if fast moves look shaky, smaller for less delay in live output |
| `--name dance` | added to the file name |
| `--vmc` | also send it live, see below |

## What can be read

| | |
|---|---|
| Head, controllers (grip) | Yes |
| Trigger, grip, stick, A/B/X/Y, menu, and touching them | Yes. Good for finger poses |
| Trackers of SlimeVR or Standable | Those the VR server has, by their name there. With Standable's proxy these are Standable's trackers |
| Finger joints | With `--hands`, if hand tracking is on in WiVRn |
| Oculus/Meta button, vibration | No |
| Standable's whole skeleton (more than its 8 trackers), VRChat's avatar | No: they never reach the VR server. SlimeVR's own bones can be had from SlimeVR itself (its VMC output or BVH recording) |

## Blender

`blender/import_mocap.py`, Blender 5.0 or later. Open it in the Scripting tab, set `FILE`, run; or

    blender --background --python blender/import_mocap.py -- RECORDING.jsonl OUT.blend

One empty per device, with buttons as animated custom properties (`["trigger"]`, `["stick"]`...) on `left` and `right`: use them as drivers. An upright device has no rotation in Blender. Uses room coordinates and skips the parts where the room was not known; `--raw` takes everything in VR coordinates. Recordings play in real time at the frame rate of the scene.

Other programs: `python3 -m shared.mocap csv FILE OUT.csv`.

## Live, over VMC

    python3 -m shared.mocap live                          # to 127.0.0.1:39539, no file
    python3 -m shared.mocap start --vmc 127.0.0.1:39540   # and record

[VMC](https://protocol.vmc.info/english) is OSC over UDP, understood by many avatar programs and Blender add-ons. Off by default and only to this PC. Sends `Hmd/Pos`, `Con/Pos`, `Tra/Pos` for devices and `Con` for buttons, in VR coordinates, or `--space room` (nothing moves while the room is unknown). It has no avatar bones: a program that only takes finished bones won't move.

## File format: `room-mocap`, version 1

One JSON object per line. The order of lines counts. Metres, y up, right handed; a pose is `[x, y, z, qx, qy, qz, qw]`.

    {"format": "room-mocap", "version": 1, "started": 1767268800.0, "rate": 60, "hands": false, "space": "openxr_stage", ...}
    {"t": 0.3, "room": {"position": [...], "orientation": [...]}}
    {"t": 0.3, "devices": {"head": {"name": "WiVRn HMD", "serial": "...", "kind": "head"}, "left": {...}, "hips": {"kind": "tracker", ...}}}
    {"t": 0.31, "p": {"head": [...], "left": [...]}, "i": {"left": {"trigger": 0.5, "stick": [0, 1], "lower": 1}}}
    {"t": 9.7, "lost": "the VR server is closing"}
    {"t": 80.2, "end": "stopped", "frames": 4210}

- `t`: seconds since the start. `started` is the clock time of 0.
- `p`: devices that are tracked, in the PC's STAGE space (raw). A device that isn't tracked is left out. `guess` lists those the VR server only estimates.
- `room`: the pose of the room in that space, from this line on; `null` while unknown, with a `why`. Room coordinates: `p_room = inverse(room) * p`. It is kept apart so nothing is lost when the room is found late.
- `i`: inputs. `trigger`, `grip` 0 to 1; `stick` x, y; the rest 0 or 1: `lower` (A or X), `upper` (B or Y), `menu`, `stick_click`, and `lower_touch`, `upper_touch`, `trigger_touch`, `stick_touch`, `thumbrest_touch`.
- `h`: finger joints, in the order of OpenXR's `XrHandJointEXT`; `null` for a joint without a position.
- No `end`: it was cut off. Everything up to the last whole line is good.

`shared/mocap.py` has `read(path)`, which gives every moment in both coordinates. New fields can appear; skip what you don't know.

### Tracking source

`python3 -m shared.xr stream` prints the `devices` and `p` lines with `t` in nanoseconds of the system's monotonic clock, and `{"end": reason}`. Any program that prints the same can replace it.

## Test

    python3 -m unittest tests.test_mocap tests.test_triggers
    <python with numpy> tests/tracking_check.py ~/Projects/wivrn-piano-sim     # in the simulated headset
