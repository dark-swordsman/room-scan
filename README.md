# room-scan

Makes a 3D point cloud of a room from the Quest 2's passthrough view, using a screen recording plus the head tracking from our "WiVRn Piano" app (piano4 or later). Experimental, written by an AI assistant (Claude). Scans show your home: `scans/` is not in git.

## Use

1. Lights on. In WiVRn Piano (piano11 or later): both thumbsticks > Debug. "PC recorder" should say "ready".
2. Press Record. After a 3 second countdown the room fills the view. Surfaces turn blue as they are measured, brighter where more pictures agree. Move slowly, sideways as well as turning.
3. **It only stops when you press A.** B cancels and deletes the recording.
4. The scan opens in Firefox a few seconds later. Everything is in `scans/<time>/`: `room-3d.html`, `room.ply` (Blender, MeshLab), `spots.npz` (details for Find my room), `live.log`, the video and the head positions. In the 3D page, "Whole scan" zooms out to show everything, and the "Cut near" and "Cut far" sliders hide what is in front of or behind the part you want to see.

Plain walls without any pattern may stay unpainted: there is nothing on them to measure.

The PC side is `recorder.py` (starts `live.py` for each recording), run by the user service `room-scan-recorder`:
- Log: `journalctl --user -u room-scan-recorder -f`
- Off: `systemctl --user disable --now room-scan-recorder` (on: `enable --now`)
- It only records after the button is pressed. It talks to the headset over wireless adb, and the paint uses port 47600 on this PC only.

### Put the piano box back after a restart (piano8 or later)

1. Once: Debug > Record the whole room (30 s, floor and walls), then Mark the piano, then Debug > Save as my room. Don't restart the app in between. Saving takes about half a minute.
2. After a restart: Debug > Find my room, and look around slowly. When it is sure, the controllers buzz and the box moves to the piano, usually within a few seconds; it gives up after 60.

If it fails, the box stays where it was. Look at more of the room, with the lights as they were when you saved it. The saved room is in `room/` (private, not in git), the one before it in `room/old/`. Each try keeps its log in `scans/<time>/live.log`.

### Measure and correct the error

- **Show the saved room** (piano11 or later): after Find my room, Debug > Show draws the saved room over the real one. Blue-green dots are details, orange dots are surfaces. Hold A and move the right controller to shift it; it follows at a quarter of the speed and turns around the controller. B saves and closes. The box moves along, and check points use the corrected place until the app restarts. The saved room itself does not change.
- **Check points:** Debug > Touch points. Touch the same corners with the front tip of the right controller after each Find my room. The first touch of each point is the reference; later ones show how far off they are.
- **Fine-tune the box:** hold A and move the right controller; the box follows at a quarter of the speed. B saves. This changes the box now, not the saved room.
- `./.venv/bin/python points.py` lists every touch and adjustment, and shows whether the errors look like a shift, a turn or a wrong size.

### Test without the headset

`sim/make.py scans/<time> <folder>` turns a recording into a stand-in headset, and `sim/run.sh <folder> <seconds>` runs live finding on it. Project story and publishing checklist: `docs/DEVLOG.md`.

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
3. Matched details across both eyes and several frames give the leftover clock offset, with head positions held fixed. The lens shape comes from `lens.json`.
4. For every frame, the GPU tests 128 distances per pixel and keeps the one where the other eye and nearby frames look most alike.
5. Each point is looked up in up to 16 nearby frames. If at least two of them agree on the distance, the average is kept.
6. `live.py` (Find my room) recognises details instead: `landmarks.py` remembers what small spots look like and where they are, finds them again in the live video, and solves the turn and shift that puts them on the right pixels.
7. `match.py`, for whole scans, tries every turn and shift at once on the GPU and counts overlapping cells, then slides the surfaces together. It only turns around the vertical, because the headset knows which way is down.

## Check and fix

- `check.py room.ply` prints how flat the biggest flat surface is.
- Debug page says "PC recorder: not running": check the service and that `adb devices` lists the headset.
- "failed: only N head positions": the headset lost tracking or the log dropped lines. Record again.
- Match error above about 5 px: the lens or clock fit failed. Record again, slower and brighter.
- Few points: too dark, or not enough sideways movement.

Remove: delete this folder. First turn the service off and delete `~/.config/systemd/user/room-scan-recorder.service`. The app only logs head positions while recording.

## License

MIT, see [LICENSE](LICENSE). The headset app (WiVRn Piano) is a fork of WiVRn and stays under GPL 3 or later; this project only talks to it over adb and a socket and contains none of its code.
