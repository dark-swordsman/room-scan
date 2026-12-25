# Finding a room with a Quest 2: project log

Raw material for a write-up or video. Numbers come from the test notes; "simulated" means an old recording played back as a stand-in headset. Pictures and recordings show a real home and stay in `scans/`, `room/` and `media/`, which are not in git.

## The story so far (all on 2026-12-25)

1. **The wish.** See a real piano while in VR. A box cut out of the WiVRn picture shows passthrough, and it stays perfectly in place.
2. **The problem.** After every app restart the headset's coordinates jump: 2.9 m and 84 degrees once, 3.9 m and 152 degrees another time. The box is then somewhere else in the room.
3. **The obstacle.** Apps can't read the Quest 2's cameras. But a screen recording over adb includes passthrough, for both eyes.
4. **First 3D scan.** From 12 frames, solving lens, movement and shape together. The piano's keys came out 80 to 86 cm wide (real: about 85).
5. **dark's idea: use the head tracking.** The app writes down where each eye is for every frame. That replaces the hardest unknown. Typical match error 1.9 pixels at full size.
6. **Own GPU depth solver.** From 62 s to about 8 s for the depth step, then a quarter and an eighth of the resolution for more speed.
7. **Matching two scans.** Like a 3D jigsaw: try every turn and shift, count overlaps. Found the room 9 times out of 9, 8 to 14 mm off.
8. **Find my room, first version.** After a restart the box went back to the piano; by eye exact, or 1 cm off at most. 11 s of waiting.
9. **dark's idea: colour the feedback.** Passthrough is grey, so progress drawn in pure blue disappears when the scanner reads only red. In simulation 98% of the points survived.
10. **dark's idea: borrow from SLAM.** Recognise distinct details instead of matching surfaces. 3-second pieces: 33 of 33 in the right place, most within 1 cm. The surfaces were fuzzy by several centimetres, but the details in the pictures are sharp.
11. **Live.** The video is read while looking around. Each frame carries its number as a small blue bar code, so the PC knows which head position belongs to it. Simulated: 1.6 s of looking plus 0.5 to 0.8 s of waiting, instead of 5 s plus 11 s.

12. **First live try on the headset.** It found the room, but slowly: the frame number strip disappeared on bright walls, so 6 of 10 pictures could not be used. Fixed with a black background behind the strip.
13. **dark: paint the room, not the view.** The first progress display was a grid around the head. Now the PC measures surfaces while recording and the headset paints them in blue, fixed in the room, brighter where better measured. Blue leaks into red by only 3% on the real headset (1 step for every 36). Simulated: paint about 55 ms after a picture arrives.

14. **First full-space recording.** 4 minutes 8 seconds, 165 square metres painted, 62,000 details, saved as the new room. Finding it took 1.8 s of looking.
15. **The 16 second mystery.** Every live run waited 16 s before the first picture. A "low delay" decoder flag threw away the very first picture, and the headset only sends the next complete one 900 frames later. Found by replaying the real video at normal speed; the simulation had hidden it by sending complete pictures every second. Also means the first 13 s of recording 14 were not measured, though they are in the saved video.
16. **Cross-check.** The piano was marked by hand in two different sessions. Carried over through the found room, the two marks agree within about 1 cm.

17. **Paint, seen for real.** dark: "the paint landed perfectly. It looked beautiful." Mirrors were recorded too: a mirror looks like a real room behind the glass, so expect false points there.
18. **Show the saved room.** Dots over the real room, movable by hand. Simulated only so far.

## Things that surprised us

- The screen recording runs at 45 frames a second, but the cameras only give 30: every third frame is a repeat, moved to fit the head. Found by comparing camera grain.
- More frames only help up to a point: random noise averages out, errors that always lean the same way don't.
- The headset seems to think the floor is about 60 cm lower than it is. Not confirmed with a tape measure.
- 10 Mbit/s video matches as well as 160.

## Dead ends and mistakes

- The first solver used 12 frames and gave a key depth between 12 and 20 cm. More frames fixed it: 15.3 cm.
- A list of 198 frame numbers was too long for ffmpeg, so the first 20-second recording "failed". The recording itself was fine.
- Surface matching sometimes locked on 5 to 20 cm off with short, one-sided glances.

## Pictures worth making

- Before and after: box in the wrong place, then on the piano (needs a new recording in the headset).
- `views.png`-style top view with the head's path in red; scan 1 before (204,000 points) and after (628,000) the agreement check.
- The blue checkerboard next to what the scanner sees (red only).
- Chart: error against resolution and frame rate (table in the test notes).
- Chart: waiting time per version: 11 s, then under 1 s.

## Before publishing

- License (dark, 2026-12-25): everything we write that is separate from WiVRn is MIT. The fork stays GPL 3 or later. Never copy WiVRn code into this project.

- Code: no names, addresses or keys. The home network address `192.0.2.10` is written into `recorder.py`, `record.py` and `install-piano.sh`; make it a setting.
- `git log` shows the author name and mail address of every commit. Decide which identity to publish under before the first push; changing it later means rewriting history.
- The fork's history contains test steps. For release, squash into a few clean commits per feature on a fresh branch. Never push `ks.keystore` or `gradle.properties`.
- Every picture or scan shows the home: choose and check each one by hand.
- Say plainly that it was written with an AI assistant and is not part of WiVRn.
