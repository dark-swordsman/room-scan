# room-scan

Makes a 3D point cloud of a room from the Quest 2's passthrough view, using a screen recording plus the head tracking from our "WiVRn Piano" app (piano3 or later). Experimental, written by an AI assistant (Claude). Scans show your home: `scans/` is not in git.

## Use

1. In WiVRn Piano: both thumbsticks > Piano box > Mark the piano. The room fills the view. Don't press A.
2. On the PC: `./record.py 10` records 10 seconds after a spoken countdown. Lights on, move slowly, sideways as well as turning. Press B on the headset afterwards.
3. `.venv/bin/python scan.py scans/<time>`, then open `scans/<time>/room-3d.html`. `room.ply` opens in Blender or MeshLab.

Setup: `python3 -m venv .venv && .venv/bin/pip install numpy scipy opencv-python-headless 'cupy-cuda13x[ctk]'`. Needs an NVIDIA card, adb and ffmpeg.

## How it works

1. `screenrecord` stamps each video frame with the headset's boot clock, and the app logs the head position with the same clock.
2. Frames are shrunk by averaging, which also removes noise.
3. Matched details across frames give the lens shape and the leftover clock offset, with head positions held fixed.
4. For every frame, the GPU tests 128 distances per pixel and keeps the one where the other eye and nearby frames look most alike.
5. Points that several frames agree on are kept.

## Check and fix

- `check.py room.ply` prints how flat the biggest flat surface is.
- "Too few head positions": the app was not in marking mode, or is older than piano3.
- Match error above about 5 px: the lens or clock fit failed. Record again, slower and brighter.
- Few points: too dark, or not enough sideways movement.

Remove: delete this folder. The app only logs head positions while marking.
