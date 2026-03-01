# Weekly Planner — Setup Guide

## 1 · Install Python dependencies

```bash
pip install -r requirements.txt
```

---

## 2 · Connect to Google Calendar

### a) Create a Google Cloud project

1. Go to https://console.cloud.google.com
2. Create a new project (e.g. "Weekly Planner")
3. Enable the **Google Calendar API**:
   - Search "Google Calendar API" → Enable

### b) Create OAuth 2.0 credentials

1. Go to **APIs & Services → Credentials**
2. Click **Create Credentials → OAuth client ID**
3. Choose **Desktop app**
4. Download the JSON file → rename it `credentials.json`
5. Copy it to:

```
~/.weekly_planner/credentials.json
```

On the first run the app will open a browser window asking you to
authorise access. After that a `token.json` is saved and you won't
be asked again.

---

## 3 · Run the app

```bash
python weekly_planner.py
```

Add `--force` to open it even if you already opened it today:

```bash
python weekly_planner.py --force
```

---

## 4 · Auto-run on first login

### macOS — LaunchAgent

Create `~/Library/LaunchAgents/com.weeklyplanner.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.weeklyplanner</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>/YOUR/PATH/TO/weekly_planner.py</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
</dict>
</plist>
```

Then load it:

```bash
launchctl load ~/Library/LaunchAgents/com.weeklyplanner.plist
```

### Windows — Task Scheduler

1. Open **Task Scheduler**
2. Create a Basic Task → "Weekly Planner"
3. Trigger: **At log on**
4. Action: Start a program
   - Program: `python`
   - Arguments: `C:\path\to\weekly_planner.py`
5. Finish

### Linux — .desktop autostart

Create `~/.config/autostart/weekly-planner.desktop`:

```ini
[Desktop Entry]
Type=Application
Name=Weekly Planner
Exec=python3 /home/YOU/weekly_planner.py
Hidden=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
```

---

## 5 · Data location

All data is stored locally in `~/.weekly_planner/`:

| File             | Purpose                          |
|------------------|----------------------------------|
| `planner.db`     | SQLite database (tasks)          |
| `credentials.json` | Your Google OAuth credentials  |
| `token.json`     | Auth token (auto-generated)      |
| `last_run.txt`   | Tracks first-login gate          |

---

## 6 · Features

- **7-day view** with scrollable task lists per day
- **Navigate** weeks with ◀ / ▶ arrows
- **Add events** by clicking **+** on any day header
- **Recurring events**: Every Day or Every Week
- **Colors**: 8 accent colors per task
- **Delete** any task with the ✕ button
- **Google Calendar sync**: pulls your GCal events in; pushes new tasks out
- **Bidirectional**: deletions also remove the event from Google Calendar
- **First-login gate**: only pops up once per day (bypass with --force)
