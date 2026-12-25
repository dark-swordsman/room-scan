# room-scan

Makes a 3D point cloud of a room from the Quest 2's passthrough view, using a screen recording plus the head tracking from our "WiVRn Piano" app (piano4 or later). Experimental, written by an AI assistant (Claude). Scans show your home: `scans/` is not in git.

## Use

1. Lights on. In WiVRn Piano (piano4 or later): both thumbsticks > Debug. "PC recorder" should say "ready".
2. Set the length (20 s by default) and press Record. After a 3 second countdown the controllers buzz and the room fills the view. Move slowly, sideways as well as turning. They buzz again at the end. B cancels.
3. The scan opens in Firefox by itself; the Debug page shows progress and the result. Everything is kept in `scans/<time>/`: `room-3d.html`, `room.ply` (Blender, MeshLab), `scan.log`, the video and the head positions.

Redo a scan with other settings: `.venv/bin/python scan.py scans/<time> --scale 2 --out half`.

The PC side is `recorder.py`, run by the user service `room-scan-recorder`:
- Log: `journalctl --user -u room-scan-recorder -f`
- Off: `systemctl --user disable --now room-scan-recorder` (on: `enable --now`)
- It only records after the button is pressed. It talks to the headset over wireless adb.

`record.py` is the older way, started from the PC. It needs piano3.

Setup: `python3 -m venv .venv && .venv/bin/pip install numpy scipy opencv-python-headless 'cupy-cuda13x[ctk]'`. Needs an NVIDIA card, adb and ffmpeg.

## How it works

1. `screenrecord` stamps each video frame with the headset's boot clock, and the app logs the head position with the same clock.
2. Frames are shrunk by averaging, which also removes noise.
3. Matched details across frames give the lens shape and the leftover clock offset, with head positions held fixed.
4. For every frame, the GPU tests 128 distances per pixel and keeps the one where the other eye and nearby frames look most alike.
5. Points that several frames agree on are kept.

## Check and fix

- `check.py room.ply` prints how flat the biggest flat surface is.
- Debug page says "PC recorder: not running": check the service and that `adb devices` lists the headset.
- "failed: only N head positions": the headset lost tracking or the log dropped lines. Record again.
- Match error above about 5 px: the lens or clock fit failed. Record again, slower and brighter.
- Few points: too dark, or not enough sideways movement.

Remove: delete this folder. First turn the service off and delete `~/.config/systemd/user/room-scan-recorder.service`. The app only logs head positions while recording.
