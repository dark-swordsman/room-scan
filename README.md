# room-scan

Makes a 3D point cloud of a room from the Quest 2's passthrough view, and finds that room again after the headset's coordinates have jumped. It uses a screen recording over adb plus the head tracking from [WiVRn Piano](https://github.com/dark-swordsman/WiVRn), our unofficial version of the WiVRn headset app.

**Experimental.** Written with an AI assistant (Claude), tested on one Quest 2 and one Linux PC with an NVIDIA card. Not part of WiVRn: please don't report problems with it there.

**Private by default.** Scans and videos show your home. `scans/` and `room/` stay on your PC and are ignored by git. Nothing is uploaded.

## Setup

Needs Linux, an NVIDIA card, `adb` connected to the headset (wireless debugging), `ffmpeg`, and WiVRn Piano on the headset.

    git clone https://github.com/dark-swordsman/room-scan ~/Projects/room-scan && cd ~/Projects/room-scan
    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    cp systemd/room-scan-recorder.service ~/.config/systemd/user/   # change the path in it if you cloned elsewhere
    systemctl --user daemon-reload && systemctl --user enable --now room-scan-recorder

The Quest is picked from `adb devices` by its model. With more than one, set `QUEST_SERIAL`. `lens.json` holds the lens shape measured on one Quest 2; another headset may need its own (`lens.py`).

## Use

1. Lights on. In WiVRn Piano (piano11 or later): both thumbsticks > Debug. "PC recorder" should say "ready".
2. Press Record. After a 3 second countdown the room fills the view. Surfaces turn blue as they are measured, brighter where more pictures agree. Move slowly, sideways as well as turning.
3. **It stops when you press A**, or by itself after 30 minutes (piano12; an hour before that), with a message one minute earlier. Both keep the recording. B cancels and deletes it.
4. The scan opens in Firefox a few seconds later. Everything is in `scans/<time>/`: `room-3d.html`, `room.ply` (Blender, MeshLab), `spots.npz` (details for Find my room), `live.log`, the video and the head positions. In the 3D page, "Whole scan" zooms out to show everything, and the "Cut near" and "Cut far" sliders hide what is in front of or behind the part you want to see.

If something else goes wrong while recording:
- App closed, or connection lost for more than a minute: what was recorded until then is finished and kept.
- Screen recording stops: it is started again, and the recording goes on.
- Graphics memory full: the scan ends at once and the headset says so. Close a game and record again.
- Disk full: the scan is finished without the video. 30 minutes of video need about 10 GB; the status in the headset says so when there is less.
- Recorder restarted: that recording is lost, and the headset says so.

Long recordings: from about 5 minutes on, only pictures from new places are kept for the details, and the pictures that others replace best are dropped, so memory stays limited. Nothing stops earlier because of that.

Plain walls without any pattern may stay unpainted: there is nothing on them to measure.

The PC side is `recorder.py` (starts `live.py` for each recording), run by the user service `room-scan-recorder`:
- Log: `journalctl --user -u room-scan-recorder -f`
- Off: `systemctl --user disable --now room-scan-recorder` (on: `enable --now`)
- It only records after the button is pressed. It talks to the headset over wireless adb, and the paint uses port 47600 (room warnings: 47601) on this PC only.

### Put the piano box back after a restart (piano8 or later)

1. Once: Debug > Record the whole room (floor and walls), then Mark the piano, then Debug > Save as my room. Don't restart the app in between. Saving takes about half a minute.
2. After a restart: Room > Find my room, and look around slowly, in all directions. From piano15 on, bars above and below the frame number show how well the room lines up: they grow from red to green, with a white mark at about 5 cm. From there on the controllers buzz once and A takes it; looking longer makes it better, and at about 1 cm it ends by itself. Room > "Find my room ends at" changes that to 2 or 0.5 cm (piano16; piano15 always ended at 2). The search gives up after 60 seconds, or takes the best match it is sure of and warns when that may be more than 5 cm off. Older versions end when the match is good enough.

If it fails, the box stays where it was. Look at more of the room, with the lights as they were when you saved it. The saved room is in `room/` (private, not in git), the one before it in `room/old/`. Each try keeps its log in `scans/<time>/live.log`.

### Add to the saved room (piano14 or later)

For another floor, or more detail somewhere. Everything you marked stays where it is, because the coordinates of the room stay.

1. Room > Find my room, then walk to the part you want to add, without restarting the app.
2. Room > Room scan > Add to it. Record as usual, A ends it. The status says how many square metres are new, usually within a minute.
3. Not good? "Take it out" on the same page removes the last addition. The last 5 steps are kept in `room/added/` (private, not in git).

- If the recording shows enough of the saved room (40 details, for example the first steps of the stairs), it is lined up by those. Otherwise the place from Find my room is used, and the headset's own drift on the way there stays in: start in the known part when you can.
- Two recordings of the same place never agree exactly: 18 mm between two of one whole flat. Recording everything again makes surfaces thicker, not better. Use Record and Save as my room for that.
- Upper floors get their own floor plan, warning dots and suggestions.
- By hand: `.venv/bin/python add.py scans/<time>`, `add.py undo`. Test: `.venv/bin/python -m unittest tests.test_add`

### Measure and correct the error

- **Show the saved room** (piano11 or later): after Find my room, Debug > Show draws the saved room over the real one. Blue-green dots are details, orange dots are surfaces. Hold A and move the right controller to shift it; it follows at a quarter of the speed and turns around the controller. B saves and closes. The box moves along, and check points use the corrected place until the app restarts. The saved room itself does not change.
- **Adjust the room** (piano15 or later): Room > Adjust shows the floor plan and everything that was marked over the real room. Touch the real corner of a marked wall or box with the front tip of the right controller and pull the trigger: the room jumps there. A second corner, far from the first, also corrects the turn, and more of them make it better. Or hold the grip and drag. The right stick turns the room or moves it up and down, which nothing else does. B saves, holding B takes the last change back.
- **Several boxes** (piano12 or later): Find my room moves all of them. With the [room service](docs/SHARED-ROOM.md) running, other programs can see the boxes, and Room > "Cutouts from the PC" adds rectangles that were named there, such as monitors.
- **On its own** (piano12 or later): with a saved room and the recorder running, the app looks for the room once when the first stream starts, and suggests it when the headset moved its coordinates. Room > Find my room automatically turns that off.
- **Check points:** Debug > Touch points. Touch the same corners with the front tip of the right controller after each Find my room. The first touch of each point is the reference; later ones show how far off they are. The right stick chooses the number. From piano12 on the saved points are drawn in the room with their numbers, and a touch more than 30 cm from the saved place has to be confirmed.
- **Fine-tune the box:** hold A and move the right controller; the box follows at a quarter of the speed. B saves. This changes the box now, not the saved room.
- `./.venv/bin/python points.py` lists every touch and adjustment, and shows whether the errors look like a shift, a turn or a wrong size.

### Room warnings during a game

**A help for moving around, not a safety system.** Keep the headset's own boundary on. The warnings only know the room as it was recorded: record and save it again after moving furniture. People and pets are not in it.

Newer versions of the app can draw dots on real surfaces near you, boundaries that you placed, and a faint outline of the floor plan (menu > Room). When the app asks for it, the recorder starts `guard.py`, which works out the floor plan of the saved room, sends it once and stops. The first time after saving a room takes up to half a minute; the result is kept in `room/guard.bin` (private, like the rest of `room/`). It uses port 47601 on this PC only.

- `./.venv/bin/python guard.py picture plan.png` draws what it found: dots, outline, and suggested walls (orange) and furniture (green). The picture shows your home.
- Suggestions do nothing until you add them in the headset. Furniture comes out up to a few centimetres too large, and only simple shapes are suggested.
- Off: turn everything off on the Room page; then the app never asks for it.
- No dots or outline: `journalctl --user -u room-scan-recorder | grep 'floor plan'` says "sent", or why not.
- Test: `./.venv/bin/python -m unittest tests.test_guard`

### Let other programs use the room

A small local service can share the room's position and named things (monitors, zones) with overlays and other programs: [docs/SHARED-ROOM.md](docs/SHARED-ROOM.md), format in [docs/ROOM-FORMAT.md](docs/ROOM-FORMAT.md). Optional and local only.

On top of it: [trigger zones](docs/TRIGGERS.md) that switch overlay layouts or start programs when you walk into a part of the room, [screen zones](docs/SCREENS.md) that show your monitors there, and a [motion recorder](docs/MOCAP.md) for head, hands, trackers and buttons with an import for Blender.

### Make a finished recording more accurate

    .venv/bin/python after.py scans/<time>

It took 4 minutes for a 3 minute recording and 6 for a 4 minute one on a busy PC, with up to 4 GB of memory and 3 GB of graphics memory. It writes `scans/<time>/refined/` (`room.ply`, `room-3d.html`, `spots.npz`, `after.json`) and leaves the scan and the saved room alone. Details end up in more consistent places and surfaces get thinner. `--mirrors` also tries to leave out what was seen in mirrors (experimental). Undo: delete the `refined` folder. What it gained, and what did not work: `docs/DEVLOG.md`. Compare two recordings of the same room yourself with `tests/judge.py`.

### Test without the headset

`sim/make.py scans/<time> <folder>` turns a recording into a stand-in headset, and `sim/run.sh <folder> <seconds>` runs live finding on it. Project story and publishing checklist: `docs/DEVLOG.md`.

Redo a scan with other settings: `.venv/bin/python scan.py scans/<time> --scale 2 --out half`.

## How it works

1. `screenrecord` stamps each video frame with the headset's boot clock, and the app logs the head position with the same clock.
2. Frames are shrunk by averaging, which also removes noise.
3. Matched details across both eyes and several frames give the leftover clock offset, with head positions held fixed. The lens shape comes from `lens.json`.
4. For every frame, the GPU tests 128 distances per pixel and keeps the one where the other eye and nearby frames look most alike.
5. Each point is looked up in up to 16 nearby frames. If at least two of them agree on the distance, the average is kept.
6. `live.py` (Find my room) recognises details instead: `landmarks.py` remembers what small spots look like and where they are, finds them again in the live video, and solves the turn and shift that puts them on the right pixels. How far off that may be (`landmarks.about`) comes from how much the answer could still move with other spots of the same quality, times 3. Compared with full recordings of the same room, 61 short pieces that were shown as under 3 cm were at most 3.6 cm off, and the others up to 6.3 cm. That was measured against the recording each piece came from. Between two separate looks of 10 to 15 seconds, each shown as 1.1 to 2.2 cm, the answers were 1.8 to 4.5 cm apart in four recordings, so the headset's drift and the scan itself matter more than the estimate below 2 cm. In those recordings it levelled off between 0.9 and 1.9 cm after 12 seconds and never got near 0.5 cm.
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
