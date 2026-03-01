"""
Weekly Planner — Google Calendar Sync
Runs on first login of the day, shows the next 7 days,
lets you add/remove tasks and recurring appointments.
"""

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import sqlite3
import json
import os
import sys
import datetime
from pathlib import Path

# ── Google Calendar imports (graceful fallback if not installed) ──────────────
try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    GCAL_AVAILABLE = True
except ImportError:
    GCAL_AVAILABLE = False

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR      = Path.home() / ".weekly_planner"
DB_PATH       = BASE_DIR / "planner.db"
TOKEN_PATH    = BASE_DIR / "token.json"
CREDS_PATH    = BASE_DIR / "credentials.json"
LAST_RUN_PATH = BASE_DIR / "last_run.txt"

BASE_DIR.mkdir(exist_ok=True)

SCOPES = ["https://www.googleapis.com/auth/calendar"]

# ── Colors & Fonts ────────────────────────────────────────────────────────────
BG          = "#0F0F13"
CARD        = "#1A1A24"
CARD_HOVER  = "#22222F"
ACCENT      = "#6C63FF"
ACCENT2     = "#FF6584"
TEXT        = "#E8E8F0"
SUBTEXT     = "#8888AA"
SUCCESS     = "#4ECB71"
WARNING     = "#FFB347"
BORDER      = "#2A2A3A"
TODAY_BG    = "#1E1A35"
TODAY_BORDER= "#6C63FF"

FONT_TITLE  = ("Georgia", 22, "bold")
FONT_DAY    = ("Georgia", 13, "bold")
FONT_DATE   = ("Courier", 9)
FONT_TASK   = ("Helvetica Neue", 10)
FONT_SMALL  = ("Helvetica Neue", 9)
FONT_BTN    = ("Helvetica Neue", 10, "bold")
FONT_TIME   = ("Courier", 9, "bold")


# ══════════════════════════════════════════════════════════════════════════════
# DATABASE
# ══════════════════════════════════════════════════════════════════════════════
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            date        TEXT,           -- 'YYYY-MM-DD' for one-off, NULL for recurring
            time        TEXT,           -- 'HH:MM' or NULL
            recurrence  TEXT,           -- NULL | 'daily' | 'weekly'
            weekday     INTEGER,        -- 0=Mon…6=Sun (for weekly recurrence)
            color       TEXT DEFAULT '#6C63FF',
            gcal_id     TEXT,           -- Google Calendar event id
            created_at  TEXT DEFAULT (datetime('now'))
        )
    """)
    conn.commit()
    conn.close()


def get_tasks_for_date(date: datetime.date) -> list:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    date_str = date.isoformat()
    c.execute("""
        SELECT id, title, time, recurrence, weekday, color, gcal_id
        FROM tasks
        WHERE date = ?
           OR recurrence = 'daily'
           OR (recurrence = 'weekly' AND weekday = ?)
        ORDER BY time ASC NULLS LAST, title ASC
    """, (date_str, date.weekday()))
    rows = c.fetchall()
    conn.close()
    return rows


def add_task(title, date, time, recurrence, weekday, color, gcal_id=None):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        INSERT INTO tasks (title, date, time, recurrence, weekday, color, gcal_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (title, date, time, recurrence, weekday, color, gcal_id))
    task_id = c.lastrowid
    conn.commit()
    conn.close()
    return task_id


def delete_task(task_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT gcal_id FROM tasks WHERE id = ?", (task_id,))
    row = c.fetchone()
    gcal_id = row[0] if row else None
    c.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()
    return gcal_id


def update_gcal_id(task_id, gcal_id):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("UPDATE tasks SET gcal_id = ? WHERE id = ?", (gcal_id, task_id))
    conn.commit()
    conn.close()


def get_all_gcal_ids() -> set:
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("SELECT gcal_id FROM tasks WHERE gcal_id IS NOT NULL")
    ids = {r[0] for r in c.fetchall()}
    conn.close()
    return ids


# ══════════════════════════════════════════════════════════════════════════════
# FIRST-LOGIN GATE
# ══════════════════════════════════════════════════════════════════════════════
def should_run_today() -> bool:
    today = datetime.date.today().isoformat()
    if LAST_RUN_PATH.exists():
        last = LAST_RUN_PATH.read_text().strip()
        if last == today:
            return False
    LAST_RUN_PATH.write_text(today)
    return True


# ══════════════════════════════════════════════════════════════════════════════
# GOOGLE CALENDAR
# ══════════════════════════════════════════════════════════════════════════════
class GoogleCalendar:
    def __init__(self):
        self.service = None

    def authenticate(self):
        if not GCAL_AVAILABLE:
            return False
        creds = None
        if TOKEN_PATH.exists():
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception:
                    creds = None
            if not creds:
                if not CREDS_PATH.exists():
                    return False
                flow = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES)
                creds = flow.run_local_server(port=0)
            TOKEN_PATH.write_text(creds.to_json())
        self.service = build("calendar", "v3", credentials=creds)
        return True

    def fetch_events(self, days=7) -> list:
        if not self.service:
            return []
        now   = datetime.datetime.utcnow()
        end   = now + datetime.timedelta(days=days)
        try:
            result = self.service.events().list(
                calendarId="primary",
                timeMin=now.isoformat() + "Z",
                timeMax=end.isoformat() + "Z",
                singleEvents=True,
                orderBy="startTime",
                maxResults=200,
            ).execute()
            return result.get("items", [])
        except Exception:
            return []

    def create_event(self, title, date_str, time_str=None, recurrence=None):
        if not self.service:
            return None
        if time_str:
            dt = f"{date_str}T{time_str}:00"
            start = {"dateTime": dt, "timeZone": "America/Sao_Paulo"}
            end_t = (datetime.datetime.fromisoformat(dt) + datetime.timedelta(hours=1)).isoformat()
            end   = {"dateTime": end_t, "timeZone": "America/Sao_Paulo"}
        else:
            start = {"date": date_str}
            end   = {"date": date_str}

        body = {"summary": title, "start": start, "end": end}

        if recurrence == "daily":
            body["recurrence"] = ["RRULE:FREQ=DAILY"]
        elif recurrence == "weekly":
            body["recurrence"] = ["RRULE:FREQ=WEEKLY"]

        try:
            ev = self.service.events().insert(calendarId="primary", body=body).execute()
            return ev.get("id")
        except Exception:
            return None

    def delete_event(self, gcal_id):
        if not self.service or not gcal_id:
            return
        try:
            self.service.events().delete(calendarId="primary", eventId=gcal_id).execute()
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════════════
# ADD TASK DIALOG
# ══════════════════════════════════════════════════════════════════════════════
class AddTaskDialog(tk.Toplevel):
    COLORS = [
        ("#6C63FF", "Indigo"),
        ("#FF6584", "Rose"),
        ("#4ECB71", "Mint"),
        ("#FFB347", "Amber"),
        ("#56CCF2", "Sky"),
        ("#FF8C69", "Salmon"),
        ("#C084FC", "Violet"),
        ("#34D399", "Emerald"),
    ]

    def __init__(self, parent, preselected_date=None):
        super().__init__(parent)
        self.result = None
        self.title("New Appointment")
        self.configure(bg=BG)
        self.resizable(False, False)
        self._selected_color = self.COLORS[0][0]
        self._build(preselected_date)
        self.grab_set()
        self.transient(parent)
        self.wait_window()

    def _label(self, parent, text):
        tk.Label(parent, text=text, bg=BG, fg=SUBTEXT,
                 font=FONT_SMALL).pack(anchor="w", pady=(10, 2))

    def _entry(self, parent, **kw):
        e = tk.Entry(parent, bg=CARD, fg=TEXT, insertbackground=TEXT,
                     relief="flat", font=FONT_TASK,
                     highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=ACCENT, **kw)
        e.pack(fill="x", ipady=6)
        return e

    def _build(self, preselected_date):
        pad = {"padx": 28, "pady": 0}
        self.geometry("400x560")

        # Header
        tk.Label(self, text="✦  New Appointment", bg=BG, fg=TEXT,
                 font=("Georgia", 15, "bold")).pack(pady=(24, 4))
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=28, pady=8)

        # Title
        f = tk.Frame(self, bg=BG)
        f.pack(fill="x", **pad)
        self._label(f, "TITLE")
        self.title_var = tk.StringVar()
        self._entry(f, textvariable=self.title_var)

        # Date
        f2 = tk.Frame(self, bg=BG)
        f2.pack(fill="x", **pad)
        self._label(f2, "DATE  (YYYY-MM-DD)  — leave blank for recurring only")
        self.date_var = tk.StringVar(
            value=preselected_date.isoformat() if preselected_date else "")
        self._entry(f2, textvariable=self.date_var)

        # Time
        f3 = tk.Frame(self, bg=BG)
        f3.pack(fill="x", **pad)
        self._label(f3, "TIME  (HH:MM)  — optional")
        self.time_var = tk.StringVar()
        self._entry(f3, textvariable=self.time_var)

        # Recurrence
        f4 = tk.Frame(self, bg=BG)
        f4.pack(fill="x", **pad)
        self._label(f4, "RECURRENCE")
        self.recur_var = tk.StringVar(value="none")
        row = tk.Frame(f4, bg=BG)
        row.pack(fill="x")
        for val, lbl in [("none", "None"), ("daily", "Every Day"), ("weekly", "Every Week")]:
            tk.Radiobutton(row, text=lbl, variable=self.recur_var, value=val,
                           bg=BG, fg=TEXT, selectcolor=CARD, activebackground=BG,
                           font=FONT_TASK).pack(side="left", padx=(0, 14))

        # Color
        f5 = tk.Frame(self, bg=BG)
        f5.pack(fill="x", **pad)
        self._label(f5, "COLOR")
        crow = tk.Frame(f5, bg=BG)
        crow.pack(anchor="w")
        self._color_buttons = []
        for hex_c, name in self.COLORS:
            btn = tk.Label(crow, bg=hex_c, width=3, cursor="hand2",
                           relief="flat", bd=2)
            btn.pack(side="left", padx=3, ipady=8)
            btn.bind("<Button-1>", lambda e, c=hex_c, b=btn: self._pick_color(c, b))
            self._color_buttons.append(btn)
        self._color_buttons[0].config(relief="solid", bd=3)

        # Buttons
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=28, pady=(18, 0))
        brow = tk.Frame(self, bg=BG)
        brow.pack(fill="x", padx=28, pady=16)

        tk.Button(brow, text="Cancel", bg=CARD, fg=SUBTEXT,
                  relief="flat", font=FONT_BTN, cursor="hand2",
                  command=self.destroy, padx=18, pady=8).pack(side="left")

        tk.Button(brow, text="  Add  ", bg=ACCENT, fg="white",
                  relief="flat", font=FONT_BTN, cursor="hand2",
                  command=self._submit, padx=18, pady=8).pack(side="right")

    def _pick_color(self, color, btn):
        self._selected_color = color
        for b in self._color_buttons:
            b.config(relief="flat", bd=2)
        btn.config(relief="solid", bd=3)

    def _submit(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showwarning("Missing title", "Please enter a title.", parent=self)
            return
        date  = self.date_var.get().strip() or None
        time  = self.time_var.get().strip() or None
        recur = self.recur_var.get()
        if recur == "none":
            recur = None

        # Validate date
        if date:
            try:
                datetime.date.fromisoformat(date)
            except ValueError:
                messagebox.showwarning("Invalid date", "Use YYYY-MM-DD format.", parent=self)
                return

        # Validate time
        if time:
            try:
                datetime.datetime.strptime(time, "%H:%M")
            except ValueError:
                messagebox.showwarning("Invalid time", "Use HH:MM format.", parent=self)
                return

        if not date and not recur:
            messagebox.showwarning(
                "Need date or recurrence",
                "Provide a date OR choose a recurrence.", parent=self)
            return

        weekday = None
        if recur == "weekly" and date:
            weekday = datetime.date.fromisoformat(date).weekday()

        self.result = {
            "title":      title,
            "date":       date,
            "time":       time,
            "recurrence": recur,
            "weekday":    weekday,
            "color":      self._selected_color,
        }
        self.destroy()


# ══════════════════════════════════════════════════════════════════════════════
# MAIN APPLICATION
# ══════════════════════════════════════════════════════════════════════════════
class WeeklyPlanner(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Weekly Planner")
        self.configure(bg=BG)
        self.gcal   = GoogleCalendar()
        self._gcal_connected = False
        self.today  = datetime.date.today()
        self._build_ui()
        self._connect_gcal()
        self._refresh_all()

    # ── UI SKELETON ───────────────────────────────────────────────────────────
    def _build_ui(self):
        self.geometry("1280x780")
        self.minsize(900, 600)

        # ── Top bar ──────────────────────────────────────────────────────────
        topbar = tk.Frame(self, bg=BG)
        topbar.pack(fill="x", padx=28, pady=(22, 0))

        tk.Label(topbar, text="✦ Weekly Planner", bg=BG, fg=TEXT,
                 font=FONT_TITLE).pack(side="left")

        # Status pill
        self._status_var = tk.StringVar(value="● Offline")
        self._status_lbl = tk.Label(topbar, textvariable=self._status_var,
                                    bg=CARD, fg=SUBTEXT,
                                    font=FONT_SMALL, padx=12, pady=4)
        self._status_lbl.pack(side="right", padx=(0, 0))

        # Sync button
        self._sync_btn = tk.Button(
            topbar, text="⟳  Sync", bg=ACCENT, fg="white",
            relief="flat", font=FONT_BTN, cursor="hand2",
            command=self._sync, padx=14, pady=6)
        self._sync_btn.pack(side="right", padx=12)

        # Weekday nav
        nav = tk.Frame(topbar, bg=BG)
        nav.pack(side="right", padx=12)
        tk.Button(nav, text="◀", bg=CARD, fg=TEXT, relief="flat",
                  font=FONT_BTN, cursor="hand2",
                  command=lambda: self._shift_week(-7)).pack(side="left", padx=2, ipady=4, ipadx=8)
        self._week_lbl = tk.Label(nav, bg=BG, fg=SUBTEXT, font=FONT_SMALL)
        self._week_lbl.pack(side="left", padx=8)
        tk.Button(nav, text="▶", bg=CARD, fg=TEXT, relief="flat",
                  font=FONT_BTN, cursor="hand2",
                  command=lambda: self._shift_week(7)).pack(side="left", padx=2, ipady=4, ipadx=8)
        tk.Button(nav, text="Today", bg=CARD, fg=ACCENT, relief="flat",
                  font=FONT_BTN, cursor="hand2",
                  command=self._go_today).pack(side="left", padx=(8, 0), ipady=4, ipadx=10)

        # Separator
        tk.Frame(self, bg=BORDER, height=1).pack(fill="x", padx=28, pady=14)

        # ── Days grid ────────────────────────────────────────────────────────
        self._grid_frame = tk.Frame(self, bg=BG)
        self._grid_frame.pack(fill="both", expand=True, padx=28, pady=(0, 20))

        self._week_offset = 0  # 0 = current week

    # ── NAVIGATION ────────────────────────────────────────────────────────────
    def _shift_week(self, delta):
        self._week_offset += delta
        self._refresh_all()

    def _go_today(self):
        self._week_offset = 0
        self._refresh_all()

    # ── RENDER DAYS ───────────────────────────────────────────────────────────
    def _refresh_all(self):
        for w in self._grid_frame.winfo_children():
            w.destroy()

        start = self.today + datetime.timedelta(days=self._week_offset)
        end   = start + datetime.timedelta(days=6)
        self._week_lbl.config(
            text=f"{start.strftime('%b %d')} – {end.strftime('%b %d, %Y')}")

        for i in range(7):
            day = start + datetime.timedelta(days=i)
            self._grid_frame.columnconfigure(i, weight=1, uniform="col")

        self._grid_frame.rowconfigure(0, weight=1)

        for i in range(7):
            day = start + datetime.timedelta(days=i)
            self._render_day_column(i, day)

    def _render_day_column(self, col, day: datetime.date):
        is_today = (day == self.today)

        outer = tk.Frame(self._grid_frame, bg=BG)
        outer.grid(row=0, column=col, sticky="nsew", padx=4)

        # Day header
        hdr_bg = ACCENT if is_today else CARD
        hdr_fg = "white" if is_today else TEXT
        hdr = tk.Frame(outer, bg=hdr_bg)
        hdr.pack(fill="x")

        day_name = day.strftime("%a").upper()
        day_num  = str(day.day)  # cross-platform (no %-d which is Linux-only)

        tk.Label(hdr, text=day_name, bg=hdr_bg, fg=hdr_fg,
                 font=FONT_DAY).pack(side="left", padx=12, pady=8)
        date_lbl = tk.Label(hdr, text=day.strftime("%b %d"), bg=hdr_bg,
                            fg="white" if is_today else SUBTEXT, font=FONT_DATE)
        date_lbl.pack(side="left")

        # Add button
        add_btn = tk.Label(hdr, text="+", bg=hdr_bg,
                           fg="white" if is_today else ACCENT,
                           font=("Helvetica Neue", 16, "bold"), cursor="hand2")
        add_btn.pack(side="right", padx=10)
        add_btn.bind("<Button-1>", lambda e, d=day: self._open_add_dialog(d))

        # Card body
        card_bg = TODAY_BG if is_today else CARD
        card = tk.Frame(outer, bg=card_bg,
                        highlightthickness=1,
                        highlightbackground=TODAY_BORDER if is_today else BORDER)
        card.pack(fill="both", expand=True, pady=(0, 0))

        # Scrollable tasks area
        canvas = tk.Canvas(card, bg=card_bg, highlightthickness=0)
        vsb = tk.Scrollbar(card, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)

        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, bg=card_bg)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        def on_configure(e):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def on_canvas_configure(e):
            canvas.itemconfig(window_id, width=e.width)

        inner.bind("<Configure>", on_configure)
        canvas.bind("<Configure>", on_canvas_configure)

        # Mouse-wheel scroll
        canvas.bind("<Enter>", lambda e, c=canvas: c.bind_all("<MouseWheel>",
            lambda ev, cv=c: cv.yview_scroll(-1 * int(ev.delta / 120), "units")))
        canvas.bind("<Leave>", lambda e, c=canvas: c.unbind_all("<MouseWheel>"))

        tasks = get_tasks_for_date(day)
        if not tasks:
            tk.Label(inner, text="— no events —", bg=card_bg, fg=BORDER,
                     font=FONT_SMALL).pack(pady=18)
        else:
            for (tid, title, time, recur, weekday, color, gcal_id) in tasks:
                self._render_task(inner, tid, title, time, recur, color, card_bg, day)

    def _render_task(self, parent, tid, title, time, recur, color, card_bg, day):
        row = tk.Frame(parent, bg=card_bg)
        row.pack(fill="x", padx=6, pady=3)

        # Color bar
        tk.Frame(row, bg=color, width=3).pack(side="left", fill="y")

        body = tk.Frame(row, bg=card_bg)
        body.pack(side="left", fill="x", expand=True, padx=(6, 0))

        time_str = ""
        if time:
            time_str = f"{time}  "
        if recur:
            time_str += "↻ " + recur

        if time_str:
            tk.Label(body, text=time_str, bg=card_bg, fg=SUBTEXT,
                     font=FONT_TIME).pack(anchor="w")

        tk.Label(body, text=title, bg=card_bg, fg=TEXT,
                 font=FONT_TASK, wraplength=130, justify="left").pack(anchor="w")

        # Delete button
        del_btn = tk.Label(row, text="✕", bg=card_bg, fg=SUBTEXT,
                           font=FONT_SMALL, cursor="hand2")
        del_btn.pack(side="right", padx=6)
        del_btn.bind("<Button-1>", lambda e, t=tid: self._delete_task(t))
        del_btn.bind("<Enter>", lambda e, b=del_btn: b.config(fg=ACCENT2))
        del_btn.bind("<Leave>", lambda e, b=del_btn: b.config(fg=SUBTEXT))

        # Separator
        tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", padx=6)

    # ── TASK ACTIONS ──────────────────────────────────────────────────────────
    def _open_add_dialog(self, preselected_date=None):
        dlg = AddTaskDialog(self, preselected_date)
        if dlg.result:
            d = dlg.result
            task_id = add_task(
                d["title"], d["date"], d["time"],
                d["recurrence"], d["weekday"], d["color"]
            )
            # Push to Google Calendar
            if self._gcal_connected:
                date_for_gcal = d["date"] or (datetime.date.today().isoformat())
                gcal_id = self.gcal.create_event(
                    d["title"], date_for_gcal, d["time"], d["recurrence"])
                if gcal_id:
                    update_gcal_id(task_id, gcal_id)
            self._refresh_all()

    def _delete_task(self, task_id):
        if not messagebox.askyesno("Delete", "Remove this event?", parent=self):
            return
        gcal_id = delete_task(task_id)
        if self._gcal_connected and gcal_id:
            self.gcal.delete_event(gcal_id)
        self._refresh_all()

    # ── GOOGLE CALENDAR ───────────────────────────────────────────────────────
    def _connect_gcal(self):
        if not GCAL_AVAILABLE:
            self._set_status("● GCal libs missing", ACCENT2)
            return
        if not CREDS_PATH.exists():
            self._set_status("● No credentials.json", WARNING)
            return
        try:
            ok = self.gcal.authenticate()
            if ok:
                self._gcal_connected = True
                self._set_status("● Google Calendar", SUCCESS)
            else:
                self._set_status("● Auth failed", ACCENT2)
        except Exception as ex:
            self._set_status(f"● {ex}", ACCENT2)

    def _sync(self):
        if not self._gcal_connected:
            messagebox.showinfo(
                "Not connected",
                "Google Calendar is not connected.\n\n"
                "Place credentials.json in:\n" + str(CREDS_PATH),
                parent=self)
            return
        self._set_status("⟳ Syncing…", ACCENT)
        self.update()

        # Pull events from Google Calendar
        events = self.gcal.fetch_events(days=7 + abs(self._week_offset))
        known_ids = get_all_gcal_ids()
        imported = 0

        for ev in events:
            gcal_id = ev.get("id")
            if gcal_id in known_ids:
                continue
            summary = ev.get("summary", "(no title)")
            start   = ev.get("start", {})
            date_str = start.get("date") or (start.get("dateTime", "")[:10])
            time_str = None
            if "dateTime" in start:
                time_str = start["dateTime"][11:16]

            recur_rules = ev.get("recurrence", [])
            recurrence  = None
            weekday     = None
            for r in recur_rules:
                if "DAILY" in r:
                    recurrence = "daily"
                elif "WEEKLY" in r:
                    recurrence = "weekly"
                    if date_str:
                        try:
                            weekday = datetime.date.fromisoformat(date_str).weekday()
                        except Exception:
                            pass

            add_task(summary, date_str, time_str, recurrence, weekday,
                     "#56CCF2", gcal_id)
            imported += 1

        self._refresh_all()
        self._set_status("● Google Calendar", SUCCESS)
        if imported:
            messagebox.showinfo("Sync complete",
                                f"Imported {imported} new event(s) from Google Calendar.",
                                parent=self)
        else:
            messagebox.showinfo("Sync complete",
                                "Everything is up to date!", parent=self)

    def _set_status(self, text, color=SUBTEXT):
        self._status_var.set(text)
        self._status_lbl.config(fg=color)


# ══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════
def main():
    # Pass --force to bypass the "already ran today" gate
    force = "--force" in sys.argv

    if not force and not should_run_today():
        print("Already ran today. Use --force to override.")
        sys.exit(0)

    init_db()
    app = WeeklyPlanner()
    app.mainloop()


if __name__ == "__main__":
    main()