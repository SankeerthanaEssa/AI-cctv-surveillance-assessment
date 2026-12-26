# AI CCTV Surveillance

Detects and tracks people in **recorded** CCTV videos, records entry and exit times, zone visits and restricted-area alerts in PostgreSQL, suggests possible matches between two cameras, and shows everything in a web dashboard. Videos can be uploaded, given restricted zones and processed in the dashboard itself.

> **Please note**
> - It processes **recorded video files**. Live cameras are not supported.
> - **Track IDs are not identities.** The project does not know who anyone is, or whether they are allowed in a zone.
> - **Cross-camera matching accuracy has not been validated.** The rules are tested, but no real, synchronized footage of the same people on two cameras was available. Matches are suggestions, not proven identities.

**Contents:** [Features](#features) · [Architecture](#architecture) · [Technology](#technology) · [Folder structure](#folder-structure) · [Installation](#installation) · [Run it](#run-it) · [How it works](#how-it-works) · [API](#api) · [Database](#database) · [Tests](#tests) · [Known limitations](#known-limitations) · [Demo guide](docs/DEMO_GUIDE.md)

## Features

| Feature | Status |
|---|---|
| Upload an MP4 in the dashboard, draw restricted zones and process it | Working. One video at a time |
| Read several recorded videos together | Working |
| Person detection (YOLO) and tracking (ByteTrack) | Working |
| Entry and exit time of every track | Working |
| Zones: visits, time spent and occupancy | Working. Accuracy not validated, because the sample cameras move |
| Restricted-area alerts with a snapshot | Working. The restricted zones are examples |
| Appearance comparison and cross-camera matching | Working. **Accuracy not validated on real footage** |
| REST API | Working |
| React dashboard | Working |
| Live cameras, webcam in the dashboard, login, face recognition, employee identities and permissions | Not included |

## Architecture

```mermaid
flowchart TB
    subgraph P["1. Pipeline (python -m app.pipeline)"]
        direction TB
        V["Recorded videos<br/>data/*.mp4 or uploads"] --> R["Read 5 pictures per second<br/>OpenCV"]
        R --> D["Find people<br/>YOLO + OpenVINO"]
        D --> T["Follow each person<br/>ByteTrack, one per camera"]
        T --> E["Entry and exit"]
        T --> Z["Zones and<br/>restricted-area alerts"]
        T --> A["Appearance numbers<br/>Re-ID model + OpenVINO"]
        A --> M["Cross-camera matching<br/>after the run"]
    end
    C["config/*.json<br/>cameras, zones, routes"] -.-> P
    DB[("PostgreSQL<br/>all records")]
    F["data/ folder<br/>snapshots, marked videos"]
    E --> DB
    Z --> DB
    M --> DB
    Z --> F
    subgraph W["2. Web application"]
        API["FastAPI, port 8001<br/>no AI models"] --> UI["React dashboard<br/>port 5173"]
    end
    API -. "starts it for uploads" .-> P
    DB --> W
    F --> W
```

The two halves are separate programs that share only the database and the `data/` folder:

1. **The pipeline** does the heavy AI work, saves the results and stops.
2. **The web application** shows the results. It never loads the AI models, so it stays small. For an uploaded video it starts the pipeline as a separate program and follows its progress.

How one picture is processed:

```mermaid
sequenceDiagram
    participant Video
    participant Pipeline
    participant YOLO
    participant ByteTrack
    participant Rules as Entry/exit and zone rules
    participant DB as PostgreSQL
    Video->>Pipeline: next picture (earliest of all cameras)
    Pipeline->>YOLO: picture
    YOLO-->>ByteTrack: boxes of people
    ByteTrack-->>Rules: track ID and box of each person
    Rules-->>Pipeline: started, moved, left, entered zone, alert
    Pipeline->>DB: save everything from this picture together
    Note over Pipeline,DB: After the last picture, compare the tracks of different cameras
    Pipeline->>DB: save possible matches
```

## Technology

| Job | Tool |
|---|---|
| Reading and writing video | OpenCV |
| Person detection | YOLO26 Nano (Ultralytics), run with OpenVINO |
| Person tracking | ByteTrack (included in Ultralytics) |
| Appearance comparison | `person-reidentification-retail-0277` (Intel Open Model Zoo), run with OpenVINO |
| Database | PostgreSQL with SQLAlchemy |
| API | FastAPI |
| Dashboard | React, TypeScript and Vite |
| Tests | pytest and Vitest |

It was developed on a laptop with 8 GB of memory and Intel Iris Xe graphics. No NVIDIA graphics card is needed.

## Folder structure

```
app/                  Backend (Python)
  config.py             Settings
  cameras.py            Reads the camera list
  pipeline.py           Processes the videos
  uploads.py            Uploaded videos: checks, zones, status and start
  matching.py           Matches people between cameras after a run
  main.py               Web server
  video/                Reads, writes and finds videos
  vision/               Detection, tracking, appearance and drawing
  analytics/            Rules for entry/exit, zones, alerts and matching
  database/             Tables, saving and reading
  api/                  API endpoints
config/               Camera, zone and camera route definitions (JSON)
dashboard/            Frontend (React)
docs/                 Demo guide
scripts/              Tools to download models and prepare videos
tests/                Backend tests
data/                 Videos, snapshots and logs (not in Git)
models/               AI models (not in Git)
```

## Installation

These steps are for Windows PowerShell. Run them from the project folder.

**You need:** Python 3.11, Node.js (developed with version 24), and a running PostgreSQL server (developed with version 18).

### 1. Backend packages

This is a large download, because it includes PyTorch.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The commands in this guide call `.\.venv\Scripts\python.exe` directly, so you do not need to activate the environment.

### 2. Frontend packages

```powershell
cd dashboard
npm ci
cd ..
```

### 3. Database setup

1. Create an empty PostgreSQL database named `ai_cctv_db`, for example with pgAdmin.
2. Create your settings file and fill in `DB_PASSWORD` (and the other values, if yours differ). Git ignores this file:

   ```powershell
   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
   notepad .env
   ```

3. Check the connection and create the tables:

   ```powershell
   .\.venv\Scripts\python.exe -m app.database.init_db
   ```

   It is safe to run again: existing tables and data are left alone. Add `--check` to change nothing. It does not alter existing tables if the models change later.

### 4. Model download

Downloads both models (10 MB) and checks them against known checksums:

```powershell
.\.venv\Scripts\python.exe -m scripts.download_models
```

YOLO is converted to OpenVINO format the first time the pipeline runs.

### 5. Videos

To upload videos in the dashboard, you can skip this step.

To process videos from PowerShell, put them at `data/cam1.mp4`, `data/cam2.mp4` and `data/warehouse.mp4`. They are not in Git. If you have none, see [Sample videos](#sample-videos). To use other files, edit `config/cameras.json`.

## Run it

Start the [backend](#start-the-backend) and the [frontend](#start-the-frontend), then either upload a video or process the configured cameras.

### Upload a video in the dashboard

1. Open the **Upload** page and choose an MP4 (up to 500 MB and 10 minutes).
2. Move the slider to a clear picture. Click on the floor, not on a wall, to place the corners of a restricted zone, and click the first corner again to close it. Name the zone and press **Save zones**.
3. Press **Start processing** and follow the progress. You can close the page meanwhile.
4. Open the marked video, people, zone visits and alerts from the results.

- **Zones:** there are none until you draw them. Without zones there are no zone visits and no alerts. They cannot be changed after processing has started, because results refer to them. To try other zones, upload the video again.
- **Records:** every upload is its own camera in the database, such as `upload-e6c31842`, so uploads never change each other or the configured cameras.
- **Files:** each upload is in `data/uploads/<ID>/`. Uploads are not deleted automatically.
- **Delete:** the red button in the list removes one upload with its video, records and results, after asking. It cannot be undone, and it is not possible while a video is being processed.
- **If it fails:** the page shows why, and **Try again** starts a new run. The records of the failed run are kept and marked "Incomplete" in the Run list.

The 9-second 4K warehouse video took 16 seconds to process.

### Process the configured cameras

```powershell
.\.venv\Scripts\python.exe -m app.pipeline --save-video --camera cam1 cam2
```

This takes about 40 seconds for these two sample videos (12 and 35 seconds long). Only one run can be active at a time, including uploads.

| Option | Effect |
|---|---|
| `--camera cam1 cam2` | Processes only these cameras. Without it, all cameras in `config/cameras.json` are processed together |
| `--save-video` | Saves marked videos in `data/output/`. The dashboard needs them for its Cameras page |
| `--show` | Shows the marked pictures while running. Press Q or Esc to stop |
| `--seconds 10` | Processes only the first 10 seconds of each video |

Each run adds new records with its own `run_id`. Processing the same videos again does not replace the earlier run. The log is in `data/logs/pipeline.log`.

### Start the backend

In a first PowerShell window:

```powershell
.\.venv\Scripts\python.exe -m app.main
```

### Start the frontend

In a second PowerShell window:

```powershell
cd dashboard
npm run dev
```

Open <http://127.0.0.1:5173>. Press Ctrl+C in each window to stop.

| Page | Shows |
|---|---|
| Overview | Totals, people in view over time, visits by zone, latest alerts |
| Upload | Upload a video, draw restricted zones, process it, and earlier uploads |
| Cameras | The marked recordings of the selected run |
| People | Every track with entry and exit. Select one for its timeline |
| Matches | Possible cross-camera matches, and how the tracks were compared |
| Zones | Zone shapes, occupancy, visits and time spent |
| Alerts | Restricted-area alerts with snapshots |

The **Run** list at the top right chooses which pipeline run is shown, starting with the latest. "All runs together" adds them up, so a video that was processed twice is counted twice.

### Problems

| Message | Solution |
|---|---|
| Database connection failed | Start PostgreSQL and check the values in `.env` |
| Missing tables | Run `.\.venv\Scripts\python.exe -m app.database.init_db` |
| YOLO model not found | Run `.\.venv\Scripts\python.exe -m scripts.download_models` |
| Cannot reach the backend | Start the backend. If it uses another address, copy `dashboard/.env.example` to `dashboard/.env` and change `API_URL` |
| Not enough free memory | Close other programs, such as browser tabs. Processing needs 700 MB free (`min_free_memory_mb` in `app/config.py`) |
| Not enough free disk space | Free some space. 1 GB is always kept free |
| Another video is being processed | Wait until it is finished. This includes runs started in PowerShell |
| Port 5173 is already in use | The dashboard is probably open in another window |
| No playable video for this run | Process the videos with `--save-video`. For videos in an older format, run `.\.venv\Scripts\python.exe -m scripts.convert_videos` |

## How it works

### Tracks, entry and exit

- ByteTrack gives each person a track ID. IDs belong to one camera and one run: the same number on two cameras does **not** mean the same person.
- ByteTrack looks only at position and movement, so it can swap IDs when people cross. The Re-ID model helps at those moments: a match is refused if someone else nearby looks more like the track, or if a hidden person's place is taken by someone who looks different. A person hidden for up to about 3 seconds can get their ID back.
- When nobody else is near, position decides alone. Appearance is not reliable then: in `cam1.mp4` the picture turns black and white, which makes everyone look different at once.
- Without the Re-ID model the pipeline still works, with ByteTrack alone.
- A track is saved after 3 analysed pictures. This removes brief false tracks.
- Entry is when the track was first seen. Exit is when it was last seen, recorded after 3 seconds without it.
- Both videos are treated as if they started when the run started, so a time is that moment plus the position in the video.

### Zones

For uploaded videos, zones are drawn in the dashboard. For the other cameras they are set in `config/zones.json`:

```json
{
  "cam1": [
    { "name": "left_floor", "polygon": [[0.0, 0.75], [0.4, 0.75], [0.4, 1.0], [0.0, 1.0]], "restricted": false }
  ]
}
```

- Each corner is `[x, y]` as a fraction of the picture: `[0, 0]` is top-left and `[1, 1]` is bottom-right. List the corners in order around the shape.
- **Draw zones on the floor.** A person is where their foot-point is: the bottom-centre of their box. Someone who only passes in front of a zone on a wall is not inside it. If that happens and nobody's feet enter, the results of an upload (and the pipeline log) show a warning.
- They must be on the new side of the border for 3 analysed pictures in a row. This avoids repeated visits when someone stands on the border.
- Changes apply on the next run. If you change the shape of a zone, use a new name, because old visits refer to it.

### Restricted-area alerts

A zone with `"restricted": true` raises one alert each time someone enters it. Staying inside adds nothing. Leaving and entering again raises a new alert. Each alert is linked to its zone visit and to a snapshot.

An alert means "this track entered this zone". It does not say who the person is or whether they were allowed there. That would need verified identities and permissions, which this project does not have.

The restricted zones in `config/zones.json` are examples for testing. They do not mean that anyone in the sample videos was somewhere they should not have been.

### Cross-camera matching

1. **Appearance:** about once a second, the Re-ID model turns each tracked person into 256 numbers. Their average is saved.
2. **Camera order and travel time:** `config/camera_routes.json` says which way people can walk and how long it takes. Other pairs are ruled out. The route in this project is an example, not a measured distance.

   ```json
   [{ "from": "cam1", "to": "cam2", "min_seconds": 2, "max_seconds": 300 }]
   ```

3. **Similarity:** the pair must score at least `reid_similarity_threshold` in `app/config.py` (0.7).
4. **Lookalikes:** if someone else in view at the same time scores within `reid_min_margin` (0.05), nobody is matched. This avoids guessing.
5. **One to one:** each track gets at most one next track and one previous track. The most similar pairs go first.

The two person records are linked, never merged. After changing the threshold or the routes, match a run again without processing the videos:

```powershell
.\.venv\Scripts\python.exe -m app.matching            # latest run
.\.venv\Scripts\python.exe -m app.matching --run ID   # another run
```

## API

With the backend running, interactive documentation is at <http://127.0.0.1:8001/docs>.

| Endpoint | Returns |
|---|---|
| `GET /api/health` | Whether the application and database work (503 if not) |
| `GET /api/stats` | Totals. Filter: `run_id` |
| `GET /api/runs` | Runs of the pipeline, newest first |
| `GET /api/cameras` | Cameras |
| `GET /api/persons` | Tracked persons and their tracks. Filters: `camera_id`, `run_id` |
| `GET /api/persons/{person_id}/timeline` | Entry, exit, zone visits and alerts of one person, in order |
| `GET /api/events` | Tracking events. Filters: `camera_id`, `person_id`, `run_id`, `event_type`, `start_time`, `end_time` |
| `GET /api/zones` | Zones in `config/zones.json` and the database, and whether they match |
| `GET /api/zone-visits` | Zone visits and time spent. Filters: `run_id`, `camera_id`, `zone_id` |
| `GET /api/alerts` | Alerts with camera, person, zone and snapshot. Filters: `camera_id`, `run_id`, `start_time`, `end_time` |
| `GET /api/matches` | Possible cross-camera matches with similarity, travel time and both tracks. Filters: `run_id`, `person_id` |
| `GET /api/matches/summary?run_id=...` | How many tracks of a run were compared, and the highest similarity |
| `POST /api/uploads?file_name=...` | Receives an MP4 as the request body, with `Content-Type: video/mp4` |
| `GET /api/uploads` | Uploads, newest first, and the limits |
| `GET /api/uploads/{upload_id}` | Status, progress, zones and run of one upload |
| `GET /api/uploads/{upload_id}/frame?seconds=...` | One picture of the video, for drawing zones |
| `PUT /api/uploads/{upload_id}/zones` | Saves the restricted zones, before processing |
| `POST /api/uploads/{upload_id}/start` | Starts processing |
| `DELETE /api/uploads/{upload_id}` | Deletes one upload with its video, records and results |
| `GET /api/snapshots/{snapshot_id}/image` | A saved picture |
| `GET /api/videos?run_id=...` | The marked videos of one run, with their addresses |
| `GET /api/videos/{run_id}/{camera_name}` | A marked video |

Example:

```powershell
Invoke-RestMethod "http://127.0.0.1:8001/api/alerts?limit=1" | ConvertTo-Json -Depth 5
```

- **Pages:** most lists return `items`, `total`, `limit` and `offset`. Use `?limit=50&offset=50` for the second page. The largest `limit` is 200.
- **Times:** write them like `2026-01-31T09:00:00`, which means this computer's local time. Both ends are included.
- **Changes:** only the upload endpoints change anything. They can delete an upload with its results. Records of the configured cameras cannot be edited or deleted.
- **No login:** the server accepts connections only from this computer. Add a login before changing `api_host`.

## Database

| Table | Stores |
|---|---|
| `cameras` | Cameras and their video files |
| `persons` | Anonymous people, one for each track, with their appearance numbers |
| `tracking_events` | When tracks start, move and end, with their box in pixels of the original video |
| `entry_exit_records` | When a person enters and leaves a camera's view |
| `zones` | Areas drawn on a camera's picture, and whether they are restricted |
| `zone_visits` | When a person enters and leaves a zone, and for how long |
| `restricted_area_alerts` | One alert per visit to a restricted zone |
| `person_matches` | Pairs of tracks on different cameras that may be the same person |
| `snapshots` | Where saved pictures are stored |

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
cd dashboard
npm test
npm run build
cd ..
```

The backend tests use the real videos, models and PostgreSQL, but undo everything they write. Tests that need a missing video, model or password are skipped, and pytest then shows how many. Some tests expect the original sample videos, so they fail with other videos. `tests/cam2_people.json` holds the hand-made labels for `cam2.mp4`: positions of 12 numbered people, without names or pictures. Do not run them while a video is being processed: only one run can be active at a time.

## Known limitations

**Input**
- Recorded files only. Live cameras are not supported.
- Recordings processed together are assumed to start at the same moment.
- Uploads are processed one at a time, each on its own, so they are not compared for cross-camera matches.

**Cross-camera matching**
- **Accuracy is not validated.** The two sample videos show different people, so they contain no correct match to find. The project correctly finds none in them.
- The only test with correct matches plays one recording as two cameras. The right five people are matched, but this is an easy case, because both copies show the same pictures.
- Measuring accuracy needs synchronized videos of the same people passing two cameras that stand still, with the true identities written down.
- The model mostly sees clothing. In the sample video of people in white suits, tracks of different people score up to 0.94.
- Similarity is not a probability. 0.8 does not mean "80% sure".

**People and tracks**
- One person record means one **track**, not one real person. Someone who disappears and returns gets a new record, and possibly a new alert.
- **Track IDs can still move to another person.** `cam2.mp4` (12 people in similar white suits who keep crossing) was labelled by hand: ByteTrack alone swaps IDs 12 times, and now it is 2. People still get about 2 to 3 IDs each, mostly after being hidden for longer than 3 seconds. The settings were chosen with the three sample videos, so other videos can give other results.
- People who are far away, hidden or crowded can be missed.

**Zones and alerts**
- Accuracy cannot be checked with the sample videos, because the camera moves in all of them. A fixed shape does not stay on the same piece of floor, so a person can "enter" a zone only because the camera moved.
- When someone's feet are hidden or outside the picture, the bottom of the box is not where they stand.

**Application**
- No login and no encryption. It is meant for one computer.
- The dashboard runs with Vite's development server. There is no production deployment.
- Browser-playable videos use the encoder that is part of Windows. On other systems, the marked videos may not play in a browser.
- Old runs, snapshots and videos are not deleted automatically.

## Sample videos

Record 30 seconds from the webcam as `data/cam1.mp4`, then move the laptop and record a second view:

```powershell
.\.venv\Scripts\python.exe scripts/record_webcam.py
.\.venv\Scripts\python.exe scripts/record_webcam.py --output data/cam2.mp4
```

Or make a stand-in for the second video from the first. It is only good enough to test that two videos run together:

```powershell
.\.venv\Scripts\python.exe scripts/prepare_cam2.py
```

Neither script replaces an existing video unless you add `--overwrite`.

## Privacy and licences

- `.gitignore` keeps videos, snapshots, models, logs and `.env` out of Git. Do not commit footage of people or passwords.
- Record people only with their permission, and follow the law where you use this.
- Ultralytics YOLO is licensed under AGPL-3.0, which has conditions for sharing or offering software that uses it. The Re-ID model uses the Apache License 2.0.
