# Room reference format, version 1

A small open format that lets programs on one PC share **where a known room is right now** and **what is in it**. It is not tied to a headset, a runtime or this scanner. MIT licensed like the rest: write your own reader or your own source of positions.

## Conventions

As in OpenXR: metres, y up, right handed. An orientation is `[x, y, z, w]`. The pose of the room in a space turns room coordinates into that space:

    p_space = rotate(orientation, p_room) + position

**Room coordinates** are fixed to the real room. They belong to one saved room (`room.id`). A new scan saved as "my room" gets a new id and new coordinates, so things of one room never appear in another.

## Connecting

A Unix socket, `$XDG_RUNTIME_DIR/room-reference.sock` (or `$ROOM_REFERENCE_SOCKET`). Only the same user can open it; nothing listens on the network. Send one JSON object per line, get one JSON object per line back. `examples/read_room.py` is a complete reader.

| Send | Does |
|---|---|
| `{"op": "get"}` | The current state |
| `{"op": "subscribe"}` | The current state, then the full state again after every change |
| `{"op": "subscribe", "events": true}` | The same, plus events of trigger zones: `{"event": "trigger", "name": "on-the-couch", "zone": "couch", "when": "enter", "who": "head", "time": ...}`. They have no `position` |
| `{"op": "emit", "event": {"name": "...", ...}}` | Send such an event to those subscribers. The service does nothing else with it |
| `{"op": "put", "thing": {...}}` | Add or replace a thing by its id. Add `"room": "<id>"` to be sure it is the room you mean |
| `{"op": "remove", "id": "..."}` | Remove a thing |

Answers have `"ok": true`, or `"ok": false` and an `error`. States have `"event": "state"`. On one connection a pushed state can arrive before the answer to a request, so tell them apart by `ok`. A reader that doesn't read is disconnected: connect again.

## The state

    {"event": "state", "format": "room-reference", "version": 1, "seq": 7,
     "room": {"id": "20260101-120000"},
     "position": {
       "status": "known", "found_at": 1767268800.0, "assumed_height_offset": 0.0,
       "spaces": {
         "headset_stage": {"position": [0.1, 0, 2], "orientation": [0, 0.24, 0, 0.97]},
         "openxr_stage":  {"position": [0.1, 0, 2], "orientation": [0, 0.24, 0, 0.97]}}},
     "things": [...]}

`position.status`:
- **known**: `spaces` holds the room's pose. Use it.
- **stale**: it was known, but can't be trusted any more. `reason` says why: the headset app restarted, its coordinates jumped, or there has been no contact for 20 seconds. `spaces` is empty; the old pose is in `last_spaces`, for display only. It can become known again by itself when contact returns to the same run of the app.
- **unknown**: never found, or no room is saved. `spaces` is empty.

So a reader that only looks in `spaces` can never use an old position. If the socket closes, treat the position as unknown.

`spaces`:
- `headset_stage`: the STAGE space of the headset app itself.
- `openxr_stage`: the STAGE space of programs on this PC, as they get it from the OpenXR runtime. Missing when there is no session or the service doesn't follow it. Use this one for overlays and games. It changes when the user drags or recentres the playspace, and the real spot stays the same.

`height_offset` is the height setting reported by the headset app, `assumed_height_offset` the one the service was started with because the app doesn't report it.

`seq` goes up by one with every change while the service runs, and starts over when it restarts.

## Things

    {"id": "monitor-left", "name": "Left monitor", "type": "rect",
     "pose": {"position": [1.0, 1.2, -2.0], "orientation": [0, 0, 0, 1]}, "size": [0.6, 0.34]}

| Type | `pose` | `size` |
|---|---|---|
| `point` | the point | none |
| `rect` | centre; x to the right, y up, z out of the front | width, height |
| `box` | centre | width, height, depth |
| `zone` | centre | width, height, depth |

`id`: 1 to 64 of `a-z 0-9 . _ -`. Unknown extra fields are kept and passed on, so programs can add their own. Readers should skip a `type` they don't know.

A `zone` can also have:
- `enter_after` (1 s): how long someone must be inside before it counts.
- `margin` (0.15 m) and `leave_after` (0.5 s): how far outside, and for how long, before they have left.
- `ignore_height` (true): only look at the floor plan.

What happens in a zone is not part of it: each program decides that for itself, here in [a file of its own](TRIGGERS.md).

`source: "room-scan"` marks a thing the service made itself, such as `piano-keys` from the marked passthrough box. It can't be replaced.

## For programs that find the room

| Send | When |
|---|---|
| `{"op": "found", "room": id, "session": run, "pose": {...}}` | The room was found or corrected by hand. `pose` is the room in the headset's STAGE space, `run` any text that differs for each run of the headset app |
| `{"op": "headset", "session": run or null, "height_offset": m}` | At least every 10 seconds: which run is open now. `height_offset` is optional |
| `{"op": "moved", "reason": "..."}` | The headset's coordinates jumped. Stale until the next `found` |
| `{"op": "reload"}` | The saved room on disk changed |

## Files

All private, in the ignored folder `room/`: `position.json` (last position) and `shared/<room id>.json` (the things of that room, same shape as above).

## Versions

`version` goes up only when an existing reader would misunderstand something. New fields can appear at any time.
