# Demonstration guide

A demo of about 10 minutes. All commands are for Windows PowerShell and start in the project folder. The [README](../README.md) covers installation.

## Before the demo

1. Check that PostgreSQL is running and that all tables exist:

   ```powershell
   .\.venv\Scripts\python.exe -m app.database.init_db --check
   ```

2. Process the two camera videos once, so that there is something to show:

   ```powershell
   .\.venv\Scripts\python.exe -m app.pipeline --save-video --camera cam1 cam2
   ```

3. Have an MP4 of up to 500 MB and 10 minutes ready to upload, such as `data/warehouse.mp4`. A short one keeps the demo quick.
4. Close programs you do not need. The pipeline and the browser both use a lot of memory.

## Start the application

Window 1, the backend:

```powershell
.\.venv\Scripts\python.exe -m app.main
```

Window 2, the dashboard:

```powershell
cd dashboard
npm run dev
```

Open <http://127.0.0.1:5173>. The status at the top should say "Backend and database online".

## Part 1: upload a video (3 min)

| Step | Do | Say |
|---|---|---|
| 1 | Open **Upload** and select the video | "The file is checked and stored on this computer." |
| 2 | Move the slider, then click the corners of a zone **on the floor**, where feet will be. Click the first corner again to close it. Name it and press **Save zones** | "There are no preset zones. Only what I draw here can raise an alert." |
| 3 | Press **Start processing** | "The AI runs as a separate program. I can leave this page." |
| 4 | Press **Watch the marked video**, then open **Alerts** | "Track 2 entered the zone I drew. A track ID is a temporary number. The system does not know who this is or whether they are allowed there." |

With the sample warehouse video and a zone on the floor at the bottom centre, the result is 3 tracks for the 3 visible people, 1 zone visit and 1 alert. The upload saved on 26 December 2026 shows 4 tracks, because it was made before tracking was improved. Your numbers depend on the zone you draw.

## Part 2: two cameras (7 min)

Choose a run with **cam1, cam2** in the Run list at the top. The numbers below are for the runs made before tracking was improved on 26 December 2026. A new run has 30 tracked persons instead of 33, and the other numbers differ too, so check them before you present.

| Step | Show | Say |
|---|---|---|
| 1. The idea (1 min) | The architecture diagram in the README | "The pipeline analyses recorded videos and saves the results in PostgreSQL. The web application only reads them. This is recorded footage, not live CCTV." |
| 2. Overview (1 min) | The four totals: 2 cameras in this run, 33 tracked persons, 298 events, 17 alerts. Move the pointer over the chart | "One person record is one track, so the same person can be counted more than once." |
| 3. Cameras (1 min) | Press **Play all** | "YOLO draws the boxes, and ByteTrack keeps the ID on the same person. Restricted zones are red." |
| 4. People (1 min) | Select a person from cam2 | "This is one track from entry to exit, with its zone visits and alerts." |
| 5. Zones (1 min) | Occupancy chart and visit list | "A visit counts after three pictures inside the zone, so standing on the border does not create many visits." |
| 6. Alerts (1 min) | Open a snapshot | "There is one alert for each entry. These zones are examples. Nobody here did anything wrong." |
| 7. Matches (1 min) | The comparison numbers: 140 pairs, 30 with a possible travel time, none alike | "The two videos show different people, so finding no match is the correct result. Accuracy on real, synchronized cameras has not been validated." |
| 8. API (1 min) | <http://127.0.0.1:8001/docs>, then try `/api/stats` | "The dashboard gets everything from this API. It cannot edit records. Only uploaded videos can be deleted." |

### Optional: show the AI working

This opens two windows with the marked pictures. Press Q to stop. It adds a new, short run to the database, which then becomes the latest run. Choose the earlier run in the dashboard to see the full results again.

```powershell
.\.venv\Scripts\python.exe -m app.pipeline --show --save-video --seconds 8 --camera cam1 cam2
```

### Optional: show a successful match

The sample videos contain no correct match. This test plays one recording as two cameras, and checks that all five people are matched to themselves:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_matching.py -v
```

Say clearly that this proves the logic works, not how accurate it is on real cameras.

## Questions you may get

**Does it work with live cameras?** No. It reads recorded files.

**How accurate is the cross-camera matching?** Not known yet. It needs synchronized videos of the same people on two cameras that stand still, with the true identities written down.

**Could it confuse two people?** Yes. The model mostly compares clothing. That is why travel time is checked, lookalikes in view together are not matched, and results are called "possible matches".

**Can a track ID jump to another person?** Yes, sometimes, when people cross or hide each other. The Re-ID model reduces this: in cam2 from 12 times to 2.

**Why does my zone show no visits?** Only feet count. If the zone is on a wall, people pass in front of it without entering, and the results show a warning.

**Does it recognise faces or employees?** No. People are anonymous numbers. Deciding who may enter a zone would need verified identities and permissions, which are not part of this project.

**Can I change the zones after processing?** No, because the results refer to them. Upload the video again and draw new ones.

**Why are there more person records than people?** When someone is hidden for more than about 3 seconds, tracking starts a new record.

**Are the zone times exact?** Only if the camera stands still. In the sample videos it moves.

**Why analyse only 5 pictures per second?** It is enough to follow walking people, and it runs on a laptop without an NVIDIA graphics card.

## After the demo

Press Ctrl+C in both windows. If something goes wrong, see [Problems](../README.md#problems) in the README.
