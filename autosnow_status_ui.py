#!/usr/bin/env python3
"""
AutoSnow Device Status UI
-------------------------

A simple Tkinter-based touchscreen-friendly status dashboard for a Raspberry Pi.
Shows:
- Device IP address
- Service status for Mosquitto, FUXA, and Node-RED (systemd)
- Button to check for updates from a central server (JSON manifest)
- Optional "Update now" action (wired to an external updater command/script)

Designed for 3.5" TFTs (e.g., 320x480). Uses large fonts and simple layout.
No external Python dependencies required (std library only).

Setup
-----
1) Adjust the CONFIG section below for service names and update URLs.
2) Make executable: chmod +x autosnow_status_ui.py
3) Run on boot (optional): create a systemd service or add to autostart.

Notes
-----
- Service status uses `systemctl is-active` for systemd services.
- IP detection uses a UDP socket trick (no packets sent) to discover outbound IP.
- Update check expects a manifest JSON at UPDATE_MANIFEST_URL like:
  { "version": "1.2.3", "notes": "Fixes...", "assets": [{"name":"firmware.bin","url":"https://..."}] }
- Local version is read from LOCAL_VERSION_FILE (a plain text file containing e.g., "1.2.0").
- The "Update now" button calls UPDATE_COMMAND with optional args (adjust as needed).
"""

import json
import socket
import subprocess
import threading
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError
import tkinter as tk
from tkinter import ttk, messagebox

# ==============================
# CONFIG - adjust for your setup
# ==============================
SERVICE_NAMES = {
    "Mosquitto": "mosquitto",
    "FUXA": "fuxa",           # e.g., a systemd service you create: sudo systemctl enable fuxa
    "Node-RED": "nodered",    # default Node-RED service on Pi OS is 'nodered'
}

# How often to poll service/IP status (seconds)
POLL_INTERVAL_SEC = 5

# Update manifest and versioning
UPDATE_MANIFEST_URL = "https://auto-snow.net/firmware/latest.json"
LOCAL_VERSION_FILE = Path("/opt/autosnow/version.txt")  # adjust as needed
UPDATE_COMMAND = ["/usr/bin/python3", "/opt/autosnow/updater.py"]  # adjust to your updater
UPDATE_COMMAND_ARGS = []  # e.g., ["--manifest", UPDATE_MANIFEST_URL]

# UI sizing (good defaults for 320x480)
WINDOW_TITLE = "AutoSnow Status"
WINDOW_GEOMETRY = "320x480"  # width x height
BIG_FONT = ("Arial", 18, "bold")
MID_FONT = ("Arial", 14)
SMALL_FONT = ("Arial", 12)

# ==============================
# Utility functions
# ==============================
def get_ip_address() -> str:
    """Return the primary outbound IP address (best-effort)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Doesn't need to be reachable; no packet is sent
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        # Fallback to hostname -I (Linux)
        try:
            out = subprocess.check_output(["hostname", "-I"], text=True).strip()
            if out:
                return out.split()[0]
        except Exception:
            pass
        return "Unknown"

def is_service_active(service_name: str) -> bool:
    """Return True if a systemd service is 'active'."""
    try:
        res = subprocess.run(
            ["systemctl", "is-active", "--quiet", service_name],
            check=False
        )
        return res.returncode == 0
    except Exception:
        return False

def read_local_version() -> str:
    try:
        return LOCAL_VERSION_FILE.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return "0.0.0")
    except Exception:
        return "Unknown"

def fetch_manifest(url: str) -> dict:
    req = Request(url, headers={"User-Agent": "AutoSnow-Device/1.0"})
    with urlopen(req, timeout=10) as resp:
        data = resp.read()
    return json.loads(data.decode("utf-8"))

def compare_versions(a: str, b: str) -> int:
    """
    Compare semver-like strings a vs b.
    Return -1 if a<b, 0 if equal, +1 if a>b.
    Non-numeric parts are handled naively.
    """
    def parse(v):
        parts = []
        for p in v.split("."):
            try:
                parts.append(int(p))
            except ValueError:
                # strip non-digits
                digits = "".join(ch for ch in p if ch.isdigit())
                parts.append(int(digits) if digits else 0)
        return parts
    pa, pb = parse(a), parse(b)
    # equalize length
    L = max(len(pa), len(pb))
    pa += [0] * (L - len(pa))
    pb += [0] * (L - len(pb))
    for xa, xb in zip(pa, pb):
        if xa < xb:
            return -1
        if xa > xb:
            return 1
    return 0

# ==============================
# UI
# ==============================
class StatusDot(ttk.Frame):
    def __init__(self, master, label, **kwargs):
        super().__init__(master, **kwargs)
        self.canvas = tk.Canvas(self, width=18, height=18, highlightthickness=0, bd=0)
        self.canvas.grid(row=0, column=0, padx=(0,8))
        self.oval = self.canvas.create_oval(2,2,16,16, fill="gray", outline="black")
        self.text = ttk.Label(self, text=label, font=MID_FONT)
        self.text.grid(row=0, column=1, sticky="w")

    def set_state(self, ok: bool):
        color = "green" if ok else "red"
        self.canvas.itemconfig(self.oval, fill=color)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(WINDOW_TITLE)
        try:
            self.geometry(WINDOW_GEOMETRY)
        except Exception:
            pass
        self.configure(bg="white")
        style = ttk.Style(self)
        style.configure("TLabel", background="white")
        style.configure("TFrame", background="white")
        style.configure("TButton", font=MID_FONT, padding=8)

        # Header
        header = ttk.Frame(self, padding=10)
        header.pack(fill="x")
        ttk.Label(header, text="AutoSnow", font=BIG_FONT).pack(anchor="center")
        self.ip_label = ttk.Label(header, text="IP: …", font=MID_FONT)
        self.ip_label.pack(anchor="center", pady=(6,0))

        # Services
        svc_frame = ttk.Frame(self, padding=10)
        svc_frame.pack(fill="x", pady=(8,4))
        ttk.Label(svc_frame, text="Services", font=MID_FONT).grid(row=0, column=0, sticky="w", pady=(0,6))

        self.service_widgets = {}
        r = 1
        for name in SERVICE_NAMES.keys():
            w = StatusDot(svc_frame, name)
            w.grid(row=r, column=0, sticky="w", pady=4)
            self.service_widgets[name] = w
            r += 1

        # Version / Updates
        version_frame = ttk.Frame(self, padding=10)
        version_frame.pack(fill="x", pady=(4,8))
        self.local_version = ttk.Label(version_frame, text=f"Installed: {read_local_version()}", font=MID_FONT)
        self.local_version.pack(anchor="w")
        self.latest_version = ttk.Label(version_frame, text="Latest: —", font=MID_FONT)
        self.latest_version.pack(anchor="w", pady=(2,8))

        btn_frame = ttk.Frame(version_frame)
        btn_frame.pack(fill="x")

        self.check_btn = ttk.Button(btn_frame, text="Check for Updates", command=self.on_check_updates)
        self.check_btn.pack(side="left", padx=(0,8))
        self.update_btn = ttk.Button(btn_frame, text="Update Now", command=self.on_update_now, state="disabled")
        self.update_btn.pack(side="left")

        # Footer
        self.status_bar = ttk.Label(self, text="", font=SMALL_FONT, anchor="w")
        self.status_bar.pack(fill="x", side="bottom", padx=8, pady=6)

        # Start polling
        self._stop = False
        self.after(200, self.refresh_all)

    def set_status(self, text: str):
        self.status_bar.config(text=text)

    def refresh_all(self):
        if self._stop:
            return
        # Update IP
        ip = get_ip_address()
        self.ip_label.config(text=f"IP: {ip}")

        # Update services
        for label, svc in SERVICE_NAMES.items():
            ok = is_service_active(svc)
            self.service_widgets[label].set_state(ok)

        # Schedule next
        self.after(POLL_INTERVAL_SEC * 1000, self.refresh_all)

    def on_check_updates(self):
        def work():
            self.set_status("Checking for updates…")
            try:
                manifest = fetch_manifest(UPDATE_MANIFEST_URL)
                latest = manifest.get("version", "Unknown")
                self.latest_version.config(text=f"Latest: {latest}")
                installed = read_local_version()
                cmp = compare_versions(installed, latest) if latest != "Unknown" else 0
                if cmp < 0:
                    self.set_status(f"Update available: {installed} → {latest}")
                    self.update_btn.config(state="normal")
                else:
                    self.set_status("You're up to date.")
                    self.update_btn.config(state="disabled")
                # Optionally show notes
                notes = manifest.get("notes")
                if notes:
                    # keep it brief on tiny screens
                    messagebox.showinfo("Release Notes", str(notes)[:800])
            except HTTPError as e:
                self.set_status(f"Manifest error: HTTP {e.code}")
            except URLError as e:
                self.set_status(f"Network error: {e.reason}")
            except Exception as e:
                self.set_status(f"Error: {e}")

        threading.Thread(target=work, daemon=True).start()

    def on_update_now(self):
        # Confirm
        if not messagebox.askyesno("Confirm Update", "Proceed with update now?\nServices may restart."):
            return

        def work():
            self.set_status("Starting update…")
            try:
                cmd = UPDATE_COMMAND + UPDATE_COMMAND_ARGS
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
                if proc.returncode == 0:
                    self.set_status("Update completed successfully.")
                    # Refresh installed version
                    self.local_version.config(text=f"Installed: {read_local_version()}")
                    self.update_btn.config(state="disabled")
                else:
                    out = (proc.stdout or "") + "\n" + (proc.stderr or "")
                    self.set_status("Update failed (see details)." )
                    messagebox.showerror("Update failed", out[-2000:])
            except FileNotFoundError:
                self.set_status("Updater not found. Check UPDATE_COMMAND path.")
            except subprocess.TimeoutExpired:
                self.set_status("Update timed out.")
            except Exception as e:
                self.set_status(f"Update error: {e}")

        threading.Thread(target=work, daemon=True).start()

    def on_close(self):
        self._stop = True
        self.destroy()

def main():
    app = App()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()

if __name__ == "__main__":
    main()
