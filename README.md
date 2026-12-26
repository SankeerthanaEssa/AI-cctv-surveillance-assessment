# AI-cctv-surveillance-assessment
AI-powered CCTV surveillance system for real-time person detection, tracking, restricted zone monitoring and alerts.

> **Status:** Step 1 (project initialization) is complete. The features below are planned and not built yet.

## Planned features

- Person detection and tracking
- Cross-camera person matching
- Person entry and exit times
- Zone monitoring and time spent in each zone
- Restricted-area alerts
- Simple surveillance dashboard
- Two recorded videos or two cameras for the demo

## Technology

| Job | Tool |
|---|---|
| Reading video | OpenCV |
| Person detection | YOLO Nano, run with OpenVINO |
| Person tracking | ByteTrack |
| Cross-camera matching | Person Re-Identification model |
| API | FastAPI |
| Database | SQLite with SQLAlchemy |
| Dashboard | HTML, CSS and JavaScript |

## Project structure

```
app/
  config.py      Application settings
  video/         Reads videos and cameras
  vision/        Detection, tracking and person matching
  analytics/     Entry/exit times, zones and alerts
  database/      Database tables and queries
  api/           Web API
dashboard/       Web page files
config/          Camera and zone definitions
data/            Videos, database and snapshots (not in Git)
models/          AI model files (not in Git)
tests/           Automated tests
```

## Setup (Windows PowerShell)

Requires Python 3.11. Run these from the project folder.

1. Create the virtual environment:

   ```powershell
   py -3.11 -m venv .venv
   ```

2. Activate it:

   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

   If PowerShell blocks the script, run this and try again. It affects only the current window:

   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
   ```

3. Install the dependencies (a large download, because it includes PyTorch):

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Check the settings load:

   ```powershell
   python -c "from app.config import settings; print(settings)"
   ```

## Privacy

Do not commit CCTV footage, snapshots, databases or passwords. `.gitignore` excludes them.
