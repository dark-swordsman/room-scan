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

## Making it more accurate (2026-12-26)

Measured on stored recordings only, comparing recordings with each other. **Nobody has measured the real room yet, so none of this says how far off a scan is in reality.** Repeat with `tests/judge.py`. Settings were chosen on 052813, 052937, 044621 and the two halves of 063058; the numbers below are from other recordings, except that 063058 itself is one side of the big pair.

**Kept: corrected head positions and details (`refine.py`).** Bundle adjustment with the headset's tracking as a stiff guide, plus recognising details that were seen again later. Same detail in two separate scans, median distance:

| Pair | Details in both | Before | After |
|---|---|---|---|
| 063058 / 064619 (both whole space) | 3845, 5023 | 43.7 mm | 30.8 mm |
| 045535 / 050724 | 874, 1083 | 30.3 mm | 25.4 mm |
| 050724 / 061221 | 117, 155 | 27.7 mm | 23.8 mm |
| 054215 / 054303 | 13, 24 | 44.8 mm | 59.0 mm (too few to say) |

Find my room, 36 glances of 2 seconds from 10 recordings, compared with the place found from the whole recording (each map against its own):

| Saved room | Glances | Recognised | Middle error | 90% within |
|---|---|---|---|---|
| 064619 | plain | 100% -> 100% | 9.9 -> 6.1 mm | 40.5 -> 12.4 mm |
| 064619 | dark (30% brightness, extra noise) | 89% -> 94% | 9.3 -> 6.5 mm | 35.3 -> 11.6 mm |
| 064619 | 35% of the picture covered | 86% -> 86% | 10.2 -> 6.9 mm | 42.8 -> 10.2 mm |
| 064619 | furniture moved | 81% -> 81% | 10.2 -> 6.7 mm | 37.8 -> 12.7 mm |
| 063058 | plain | 97% -> 97% | 5.1 -> 4.7 mm | 9.4 -> 8.0 mm |
| 063058 | dark | 97% -> 97% | 5.7 -> 4.7 mm | 10.9 -> 10.3 mm |
| 063058 | 35% covered | 89% -> 94% | 6.0 -> 5.1 mm | 10.3 -> 10.4 mm |
| 063058 | furniture moved | 78% -> 78% | 5.6 -> 4.6 mm | 12.1 -> 9.5 mm |

So a big gain on one saved room and a small one on the other. "Furniture moved" pushes everything on 40% of the floor squares 20 to 60 cm; with it, one glance out of 36 on 063058 was sure and more than 10 cm wrong, before and after. Darkness, covering and moving are all made by the computer, not filmed.

Speed: played back as a live headset, Find my room needed 1.9 s of looking and 0.8 s of waiting with the old map, 1.7 and 0.7 s with the new one (2 recordings, twice each). Recording and painting run the same code as before.

**Kept: fused surfaces (`surfaces.py`, TSDF).** How far a scan's points are from the other scan's surface: 21.9 to 16.1 mm on the big pair, but no better on the two small pairs (21.6 to 21.5, 17.5 to 18.3). Flat parts got thinner on all three (30.5 to 24.5, 30.4 to 27.2, 30.3 to 26.7 mm). It keeps about 30% fewer 5 cm squares on the big pair, and 79% instead of 87% of points have a partner in the other scan: part of that is fuzz, part may be real thin things.

**Optional: mirrors (`mirrors.py`, `after.py --mirrors`).** A reflection is a flipped copy, and flipping a SIFT descriptor is only a reordering of its 128 numbers. So look for details that match the flipped version of others, all symmetrical about one upright plane. It found the one mirror that was filmed face on, about two thirds of its glass, 22,000 points behind it. No doorway or window was removed in the six other recordings tried. But it passed the limit exactly (8 pairs, 4 by chance), and it is one mirror in one home, so it stays off by default.

**Dropped:**
- Letting the correction bend freely: single pictures fitted better, but the two halves of one recording agreed *worse* (30 to 36.5 mm). Matching pixels better is not the same as being right.
- Pulling points onto big flat walls: 15.7 to 15.4 mm on the big pair, for the price of flattening pictures and switches.
- Corrected head positions for the surfaces alone: 16.1 to 15.7 mm, within the noise. They come for free, so they stay in.
- Twice as fine pictures for the surfaces: about 9% better on one tuning pair, for four times the pixels. Not tried further.
- Judging mirrors by counting look-alikes behind a plane: checked cloth and string lights score as high as a mirror.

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

## Rules for publishing

- Everything here that is separate from WiVRn is MIT. The headset app stays GPL 3 or later. Never copy WiVRn code into this project.
- No names, addresses or keys in code, notes or commit messages. Check every push.
- Every picture or scan shows a home: choose and check each one by hand.
- Say plainly that it was written with an AI assistant and is not part of WiVRn.
