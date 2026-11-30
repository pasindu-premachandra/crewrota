import argparse
import calendar
import json
import os
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
import zlib
from pathlib import Path
from tkinter import font

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import ctypes
    from ctypes import wintypes

STALE_AFTER = 6 * 3600
WEEK = 7 * 24 * 3600
REFRESH_MS = 30_000
CLOSE_CHECK_MS = 1000
TOKEN_SCAN_SECONDS = 30
TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
MUSIC_URL = "https://www.youtube.com/watch?v=tRsQsTMvPNg"
CARD_W, CARD_H = 1200, 630

BG = "#16181d"
FG = "#e6e9ef"
MUTED = "#93959b"
LINE = "#2f3136"
SURFACE = "#1e2025"
HOVER_FILL = "#2b2d32"
HOVER_LINE = "#44464b"
GREEN = "#3fb68b"
AMBER = "#e0a43a"
RED = "#e5534b"
BLUE = "#6ea8fe"
FABLE_ROW = 10


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def read(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def percent(data, key, reset_key, now):
    value = number(data.get(key))
    if value is None:
        return None
    reset = number(data.get(reset_key))
    if reset is not None and now > reset:
        return 0
    return round(value)


def reset_time(reset, now):
    if reset is None:
        return "?"
    if reset < now:
        return "-"
    return time.strftime("resets %H:%M", time.localtime(reset))


def reset_day(reset, now):
    if reset is None:
        return "?"
    while reset < now:
        reset += WEEK
    return time.strftime("resets %a %H:%M", time.localtime(reset))


def member_names(home, config):
    names = list(((read(config) or {}).get("members") or {}).keys())
    folder = home / "members"
    if not names and folder.is_dir():
        names = sorted(d.name for d in folder.iterdir() if d.is_dir())
    return names


def newest_reading(home, config):
    newest = 0
    for name in member_names(home, config):
        try:
            newest = max(newest, (home / "members" / name / "quota.json").stat().st_mtime)
        except OSError:
            pass
    return newest


def load_rows(home, config, now):
    rows = []
    for name in member_names(home, config):
        data = read(home / "members" / name / "quota.json") or {}
        ts = number(data.get("ts"))
        rows.append({
            "label": name,
            "ts": ts,
            "five": percent(data, "five_hour_pct", "five_hour_resets_at", now),
            "week": percent(data, "seven_day_pct", "seven_day_resets_at", now),
            "fable": percent(data, "fable_pct", "fable_resets_at", now),
            "five_reset": reset_time(number(data.get("five_hour_resets_at")), now),
            "week_reset": reset_day(number(data.get("seven_day_resets_at")), now),
            "stale": ts is None or now - ts > STALE_AFTER,
        })
    return rows


# When the newest member reading was measured, not when the widget last redrew.
def read_label(rows, now):
    times = [row["ts"] for row in rows if row["ts"] is not None]
    if not times:
        return "no readings yet"
    newest = max(times)
    same_day = time.localtime(newest)[:3] == time.localtime(now)[:3]
    return time.strftime("read %H:%M" if same_day else "read %a %H:%M", time.localtime(newest))


def day_label(t):
    return f"{time.strftime('%a', t)} {t.tm_mday} {time.strftime('%b', t)}"


def compact(n):
    if n >= 1e9:
        return f"{n / 1e9:.1f}B"
    if n >= 1e6:
        return f"{n / 1e6:.1f}M"
    if n >= 1e3:
        return f"{round(n / 1e3)}k"
    return str(n)


# Sums today's usage from the members' session transcripts, reading only bytes added since the last scan.
class TodayTokens:
    def __init__(self, home, config):
        self.home = home
        self.config = config
        self.day = None
        self.scans = 0
        self.total = 0
        self.output = 0

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            self.scan()
            self.scans += 1
            time.sleep(TOKEN_SCAN_SECONDS)

    def scan(self):
        now = time.localtime()
        if now[:3] != self.day:
            self.day = now[:3]
            self.midnight = time.mktime(now[:3] + (0, 0, 0, 0, 0, -1))
            self.offsets = {}
            self.seen = set()
            self.total = 0
            self.output = 0
        folders = {(self.home / "members" / name / "projects").resolve() for name in member_names(self.home, self.config)}
        for folder in folders:
            for path in folder.glob("**/*.jsonl"):
                self.read_new_lines(path)

    def read_new_lines(self, path):
        try:
            if path.stat().st_mtime < self.midnight:
                return
            with path.open("rb") as f:
                f.seek(self.offsets.get(path, 0))
                data = f.read()
        except OSError:
            return
        whole = data.rfind(b"\n") + 1
        self.offsets[path] = self.offsets.get(path, 0) + whole
        for line in data[:whole].splitlines():
            if b'"usage"' in line:
                self.add(line)

    def add(self, line):
        try:
            entry = json.loads(line)
        except ValueError:
            return
        message = entry.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
            return
        try:
            when = calendar.timegm(time.strptime(str(entry.get("timestamp"))[:19], "%Y-%m-%dT%H:%M:%S"))
        except ValueError:
            return
        key = (message.get("id"), entry.get("requestId"))  # a reply is logged once per content block, same usage each time
        if when < self.midnight or key in self.seen:
            return
        self.seen.add(key)
        usage = message["usage"]
        self.total += sum(int(number(usage.get(k)) or 0) for k in TOKEN_KEYS)
        self.output += int(number(usage.get("output_tokens")) or 0)


def bar_colour(pct):
    if pct >= 80:
        return RED
    if pct >= 60:
        return AMBER
    return GREEN


def blend(colour, alpha):
    fg = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    bg = [int(BG[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(b + (f - b) * alpha):02x}" for f, b in zip(fg, bg))


def dim(colour, stale):
    return blend(colour, 0.45) if stale else colour


def screen_box(root):
    if WINDOWS:
        user32 = ctypes.windll.user32
        left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        return left, top, left + user32.GetSystemMetrics(78), top + user32.GetSystemMetrics(79)
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def start_position(root, width, position_file):
    left, top, right, bottom = screen_box(root)
    try:
        saved = json.loads(position_file.read_text(encoding="utf-8"))
        x, y = int(saved["x"]), int(saved["y"])
        if left <= x < right and top <= y < bottom:
            return x, y
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return root.winfo_screenwidth() - width - 16, 16


if WINDOWS:
    user32, gdi32, kernel32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
    for function, result, arguments in (
        (user32.GetDC, wintypes.HDC, [wintypes.HWND]),
        (user32.ReleaseDC, ctypes.c_int, [wintypes.HWND, wintypes.HDC]),
        (user32.PrintWindow, wintypes.BOOL, [wintypes.HWND, wintypes.HDC, wintypes.UINT]),
        (user32.OpenClipboard, wintypes.BOOL, [wintypes.HWND]),
        (user32.SetClipboardData, wintypes.HANDLE, [wintypes.UINT, wintypes.HANDLE]),
        (user32.RegisterClipboardFormatW, wintypes.UINT, [wintypes.LPCWSTR]),
        (gdi32.CreateCompatibleDC, wintypes.HDC, [wintypes.HDC]),
        (gdi32.CreateCompatibleBitmap, wintypes.HBITMAP, [wintypes.HDC, ctypes.c_int, ctypes.c_int]),
        (gdi32.SelectObject, wintypes.HGDIOBJ, [wintypes.HDC, wintypes.HGDIOBJ]),
        (gdi32.GetDIBits, ctypes.c_int, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]),
        (gdi32.DeleteObject, wintypes.BOOL, [wintypes.HGDIOBJ]),
        (gdi32.DeleteDC, wintypes.BOOL, [wintypes.HDC]),
        (kernel32.GlobalAlloc, wintypes.HGLOBAL, [wintypes.UINT, ctypes.c_size_t]),
        (kernel32.GlobalLock, ctypes.c_void_p, [wintypes.HGLOBAL]),
        (kernel32.GlobalUnlock, wintypes.BOOL, [wintypes.HGLOBAL]),
    ):
        function.restype, function.argtypes = result, arguments


# PrintWindow with PW_RENDERFULLCONTENT (2) draws the window even under others; GetDIBits returns top-down BGRA.
def capture(hwnd, w, h):
    screen = user32.GetDC(hwnd)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, w, h)
    old = gdi32.SelectObject(memory, bitmap)
    ok = user32.PrintWindow(hwnd, memory, 2)
    gdi32.SelectObject(memory, old)
    pixels = ctypes.create_string_buffer(w * h * 4)
    info = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0))
    gdi32.GetDIBits(memory, bitmap, 0, h, pixels, info, 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(hwnd, screen)
    if not ok:
        raise OSError("PrintWindow failed")
    return pixels.raw


# order picks the channels out of BGRA: (2, 1, 0) gives RGB rows for the PNG, (0, 1, 2) BGR rows for CF_DIB.
def pixel_rows(raw, w, h, order):
    out = bytearray(w * h * 3)
    for i, j in enumerate(order):
        out[i::3] = raw[j::4]
    return [bytes(out[r * w * 3:(r + 1) * w * 3]) for r in range(h)]


def png_bytes(rows, w):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", w, len(rows), 8, 2, 0, 0, 0)
    pixels = zlib.compress(b"".join(b"\0" + row for row in rows), 9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def dib_bytes(rows, w):
    pad = b"\0" * (-w * 3 % 4)
    header = struct.pack("<IiiHHIIiiII", 40, w, len(rows), 1, 24, 0, 0, 2835, 2835, 0, 0)
    return header + b"".join(row + pad for row in reversed(rows))


# No owner window: a Tk window as owner adds an empty text format when Tk renders its own clipboard on exit.
def copy_image(dib, png):
    if not user32.OpenClipboard(None):
        raise OSError("clipboard busy")
    try:
        user32.EmptyClipboard()
        for kind, data in ((8, dib), (user32.RegisterClipboardFormatW("PNG"), png)):  # 8 is CF_DIB
            handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
            ctypes.memmove(kernel32.GlobalLock(handle), data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(kind, handle):
                raise OSError("clipboard write failed")
    finally:
        user32.CloseClipboard()


class Widget:
    def __init__(self, args):
        self.home = Path(args.home)
        self.config = Path(args.config)
        self.warmup_command = [args.node, args.cli, "warmup"]
        self.position_file = self.home / "widget.json"
        self.close_file = self.home / "widget.close"
        if WINDOWS:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                pass
        self.root = tk.Tk()
        self.root.title("crewrota")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG)
        self.scale = self.root.winfo_fpixels("1i") / 96
        family = "Segoe UI" if WINDOWS else "Helvetica"
        self.title_font = font.Font(family=family, size=10, weight="bold")
        self.name_font = font.Font(family=family, size=9)
        self.bold_font = font.Font(family=family, size=9, weight="bold")
        self.small_font = font.Font(family=family, size=8)
        self.width = self.px(330)
        self.canvas = tk.Canvas(self.root, width=self.width, bg=BG, highlightthickness=0)
        self.canvas.pack()
        self.warming = None
        self.sharing = None
        self.notice = None
        self.notice_job = None
        self.newest = 0
        self.tokens = TodayTokens(self.home, self.config)
        self.token_scans = 0
        self.hovered = None
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Share usage...", command=self.share)
        self.menu.add_separator()
        self.menu.add_command(label="Warm up all", command=self.warm_up)
        self.menu.add_command(label="Refresh", command=self.draw)
        self.menu.add_command(label="Quit", command=self.root.destroy)
        self.canvas.bind("<ButtonPress-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.save_position)
        self.canvas.bind("<Button-3>", lambda event: self.menu.tk_popup(event.x_root, event.y_root))
        for tag in ("share", "music", "warm"):
            self.canvas.tag_bind(tag, "<Enter>", lambda event, tag=tag: self.hover(tag))
            self.canvas.tag_bind(tag, "<Leave>", lambda event: self.hover(None))
        self.canvas.tag_bind("share", "<Button-1>", lambda event: self.share())
        self.canvas.tag_bind("music", "<Button-1>", lambda event: webbrowser.open(MUSIC_URL))
        self.canvas.tag_bind("warm", "<Button-1>", lambda event: self.warm_up())
        x, y = start_position(self.root, self.width, self.position_file)
        self.root.geometry(f"+{x}+{y}")

    def px(self, n):
        return round(n * self.scale)

    def tick(self):
        self.draw()
        self.root.after(REFRESH_MS, self.tick)

    # crew widget close asks by writing widget.close next to widget.pid; a newer quota.json or token scan redraws at once.
    def watch_for_close(self):
        if self.close_file.exists():
            self.close_file.unlink(missing_ok=True)
            self.root.destroy()
            return
        if newest_reading(self.home, self.config) > self.newest or self.tokens.scans != self.token_scans:
            self.draw()
        self.canvas.itemconfigure("clock", text=time.strftime("%H:%M"))
        self.root.after(CLOSE_CHECK_MS, self.watch_for_close)

    def hover(self, tag):
        self.hovered = tag
        self.paint_buttons()

    def paint_buttons(self):
        c = self.canvas
        c.configure(cursor="hand2" if self.hovered else "")
        for tag in ("share", "music", "warm"):
            on = self.hovered == tag
            c.itemconfigure(f"{tag}-box", fill=HOVER_FILL if on else SURFACE, outline=HOVER_LINE if on else LINE)
            c.itemconfigure(f"{tag}-icon", fill=FG if on else MUTED)
        if self.warming:
            c.itemconfigure("warm-icon", fill=AMBER)

    def draw_button(self, tag, x, y):
        self.canvas.create_rectangle(x, y, x + self.px(21), y + self.px(21), fill=SURFACE, outline=LINE, tags=(tag, f"{tag}-box"))

    # Layout from the Open Design spec, in px at 100% scale.
    def draw(self):
        c, px, w = self.canvas, self.px, self.width
        c.delete("all")
        now = time.time()
        self.newest = newest_reading(self.home, self.config)
        rows = load_rows(self.home, self.config, now)
        c.create_text(px(12), px(13), text="crewrota", anchor="w", font=self.title_font, fill=FG)
        status = "warming up..." if self.warming else read_label(rows, now)
        colour = FG if self.warming else MUTED
        if self.notice:
            status, colour = self.notice
        c.create_text(w - px(44), px(14), text=status, anchor="e", font=self.small_font, fill=colour)
        bx, by = w - px(34), px(4)
        self.draw_button("warm", bx, by)
        bolt = (12, 4, 6, 12, 10, 12, 9, 18, 15, 9, 11, 9)
        c.create_polygon([(bx if i % 2 == 0 else by) + px(n) for i, n in enumerate(bolt)], fill=MUTED, outline="", tags=("warm", "warm-icon"))
        c.create_rectangle(0, px(30), w, px(30) + 1, fill=LINE, outline="")
        if rows:
            c.create_text(px(72), px(41), text="5h", anchor="w", font=self.small_font, fill=MUTED)
            c.create_text(px(206), px(41), text="week", anchor="w", font=self.small_font, fill=MUTED)
            footer = px(88 + 34 * (len(rows) - 1) + FABLE_ROW * sum(row["fable"] is not None for row in rows))
        else:
            c.create_text(px(12), px(45), text="No crew members yet. Add one with: crew add <member>", anchor="w", font=self.small_font, fill=MUTED)
            footer = px(60)
        top = 60
        for row in rows:
            y = px(top)
            c.create_text(px(12), y, text=row["label"], anchor="w", font=self.name_font, fill=dim(FG, row["stale"]))
            self.draw_meter(px(72), y, row["five"], row["five_reset"], row["stale"])
            self.draw_meter(px(206), y, row["week"], row["week_reset"], row["stale"], row["fable"])
            top += 34 + (FABLE_ROW if row["fable"] is not None else 0)
        self.draw_footer(footer)
        height = footer + px(34)
        c.create_rectangle(0, 0, w - 1, height - 1, outline=LINE)
        c.configure(height=height)

    def draw_meter(self, x, y, pct, reset, stale, fable=None):
        c, px = self.canvas, self.px
        c.create_rectangle(x, y - px(1), x + px(76), y + px(3), fill=dim(LINE, stale), outline="")
        if pct:
            c.create_rectangle(x, y - px(1), x + px(round(76 * min(pct, 100) / 100)), y + px(3), fill=dim(bar_colour(pct), stale), outline="")
        c.create_text(x + px(112), y, text="?" if pct is None else f"{pct}%", anchor="e", font=self.bold_font, fill=dim(FG, stale))
        if fable is not None:
            c.create_rectangle(x, y + px(9), x + px(76), y + px(11), fill=dim(LINE, stale), outline="")
            if fable:
                c.create_rectangle(x, y + px(9), x + px(round(76 * min(fable, 100) / 100)), y + px(11), fill=dim(BLUE, stale), outline="")
            c.create_text(x + px(112), y + px(12), text=f"F {fable}%", anchor="e", font=self.small_font, fill=dim(MUTED, stale))
            y += px(FABLE_ROW)
        c.create_text(x, y + px(11), text=reset, anchor="w", font=self.small_font, fill=dim(MUTED, stale))

    def draw_footer(self, top):
        c, px, w = self.canvas, self.px, self.width
        middle = top + px(16)
        self.token_scans = self.tokens.scans
        total = compact(self.tokens.total) if self.token_scans else "..."
        c.create_rectangle(0, top, w, top + 1, fill=LINE, outline="")
        c.create_rectangle(1, top + 1, w - 1, top + px(33), fill=SURFACE, outline="")
        c.create_text(px(12), middle, text=total, anchor="w", font=self.bold_font, fill=FG)
        x = px(12) + self.bold_font.measure(total) + px(4)
        c.create_text(x, middle, text="tokens today", anchor="w", font=self.small_font, fill=MUTED)
        x += self.small_font.measure("tokens today") + px(8)
        if self.token_scans:
            c.create_rectangle(x, top + px(11), x + px(1), top + px(22), fill=LINE, outline="")
            c.create_text(x + px(9), middle, text=f"{compact(self.tokens.output)} out", anchor="w", font=self.small_font, fill=MUTED)
        c.create_text(w - px(69), middle, text=time.strftime("%H:%M"), anchor="e", font=self.name_font, fill=FG, tags="clock")
        bx, by = w - px(59), top + px(6)
        self.draw_button("share", bx, by)
        for x0, y0, x1, y1 in ((6, 9, 7, 17), (14, 9, 15, 17), (6, 16, 15, 17), (6, 9, 8, 10), (13, 9, 15, 10), (10, 6, 11, 13)):
            c.create_rectangle(bx + px(x0), by + px(y0), bx + px(x1), by + px(y1), fill=MUTED, outline="", tags=("share", "share-icon"))
        c.create_polygon(bx + px(10.5), by + px(3), bx + px(7), by + px(6.5), bx + px(14), by + px(6.5), fill=MUTED, outline="", tags=("share", "share-icon"))
        bx = w - px(34)
        self.draw_button("music", bx, by)
        for shape, x0, y0, x1, y1 in (
            (c.create_rectangle, 9, 5, 17, 7),
            (c.create_rectangle, 9, 7, 10, 15),
            (c.create_rectangle, 16, 7, 17, 14),
            (c.create_oval, 5, 13, 10, 17),
            (c.create_oval, 12, 12, 17, 16),
        ):
            shape(bx + px(x0), by + px(y0), bx + px(x1), by + px(y1), fill=MUTED, outline="", tags=("music", "music-icon"))
        self.paint_buttons()

    def warm_up(self):
        if self.warming:
            return
        flags = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
        self.warming = subprocess.Popen(self.warmup_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        self.draw()
        self.wait_for_warm_up()

    def wait_for_warm_up(self):
        if self.warming.poll() is None:
            self.root.after(1000, self.wait_for_warm_up)
            return
        self.warming = None
        self.draw()

    # Shows a short message in the header status slot, where "warming up..." goes.
    def notify(self, text, colour, ms):
        if self.notice_job:
            self.root.after_cancel(self.notice_job)
        self.notice = (text, colour)
        self.notice_job = self.root.after(ms, self.clear_notice)
        self.draw()

    def clear_notice(self):
        self.notice = self.notice_job = None
        self.draw()

    def share(self):
        if self.sharing:
            return
        if not self.token_scans:
            self.notify("still counting", FG, 3000)
            return
        rows = load_rows(self.home, self.config, time.time())
        n = len(rows)
        text = f"My Claude Code crew on {day_label(time.localtime())}: {compact(self.tokens.total)} tokens ({compact(self.tokens.output)} out) across {n} member{'' if n == 1 else 's'}. crewrota.pasindug.com"
        path = self.home / "share" / time.strftime("crewrota-%Y-%m-%d")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.with_suffix(".txt").write_text(text, encoding="utf-8")
            if not WINDOWS:
                self.root.clipboard_clear()
                self.root.clipboard_append(text)
                self.notify("text copied", GREEN, 4000)
                return
            self.sharing = tk.Toplevel(self.root)
            canvas = self.draw_card(self.sharing, rows)
        except Exception:
            self.finish_share(False)
            return
        self.root.after(500, self.save_card, canvas, path, True)

    # An off-screen window captures black, so the card window sits invisible on screen until it has been shown 500 ms.
    def save_card(self, canvas, path, retry):
        try:
            raw = capture(canvas.winfo_id(), CARD_W, CARD_H)
            if raw.count(0) >= len(raw) * 3 // 4:  # all black: not painted yet
                if retry:
                    self.root.after(500, self.save_card, canvas, path, False)
                    return
                raise OSError("card captured black")
            png = png_bytes(pixel_rows(raw, CARD_W, CARD_H, (2, 1, 0)), CARD_W)
            path.with_suffix(".png").write_bytes(png)
            copy_image(dib_bytes(pixel_rows(raw, CARD_W, CARD_H, (0, 1, 2)), CARD_W), png)
        except Exception:
            self.finish_share(False)
            return
        self.finish_share(True)

    def finish_share(self, ok):
        if self.sharing:
            self.sharing.destroy()
            self.sharing = None
        self.notify("card copied" if ok else "share failed", GREEN if ok else RED, 4000)

    # Open Design's V3 "crew manifest" card, in px with negative font sizes so it is 1200 x 630 at any display scale.
    def draw_card(self, top, rows):
        top.overrideredirect(True)
        top.attributes("-alpha", 0.0)
        top.geometry(f"+{self.root.winfo_x()}+{self.root.winfo_y()}")
        c = tk.Canvas(top, width=CARD_W, height=CARD_H, bg=BG, highlightthickness=0)
        c.pack()
        c.create_rectangle(40, 40, 1160, 590, fill=LINE, outline="")
        c.create_rectangle(42, 42, 1158, 588, fill=SURFACE, outline="")
        for y in range(70, 560, 20):
            c.create_rectangle(799, y, 801, min(y + 10, 560), fill=LINE, outline="")
        for y in (20, 570):
            c.create_oval(780, y, 820, y + 40, fill=BG, outline=LINE, width=2)
        c.create_rectangle(780, 18, 820, 42, fill=BG, outline="")
        c.create_rectangle(780, 588, 820, 612, fill=BG, outline="")

        c.create_text(80, 98, text="crewrota", anchor="w", font=("Segoe UI Semibold", -40), fill=FG)
        c.create_text(760, 98, text="CREW MANIFEST", anchor="e", font=("Segoe UI Semibold", -20), fill=MUTED)
        c.create_rectangle(80, 136, 760, 138, fill=LINE, outline="")
        c.create_text(300, 172, text="5h", anchor="w", font=("Segoe UI", -22), fill=MUTED)
        c.create_text(552, 172, text="week", anchor="w", font=("Segoe UI", -22), fill=MUTED)
        pitch = min(72, 288 // max(len(rows), 1))  # four rows fit at 72; more rows share the same height
        k = pitch / 72
        bar = max(4, round(12 * k))
        for i, row in enumerate(rows):
            y, stale = 186 + i * pitch + pitch // 2, row["stale"]
            c.create_text(80, y, text=f"{i + 1:02}", anchor="w", font=("Consolas", -round(22 * k)), fill=dim(MUTED, stale))
            c.create_text(124, y, text=row["label"], anchor="w", font=("Segoe UI Semibold", -round(32 * k)), fill=dim(FG, stale))
            for x, right, pct in ((300, 516, row["five"]), (552, 760, row["week"])):
                c.create_rectangle(x, y - bar // 2, x + 140, y - bar // 2 + bar, fill=dim(LINE, stale), outline="")
                if pct:
                    c.create_rectangle(x, y - bar // 2, x + max(1, round(140 * min(pct, 100) / 100)), y - bar // 2 + bar, fill=dim(bar_colour(pct), stale), outline="")
                c.create_text(right, y, text="?" if pct is None else f"{pct}%", anchor="e", font=("Segoe UI Semibold", -round(28 * k)), fill=dim(FG, stale))
            c.create_rectangle(80, y + pitch // 2, 760, y + pitch // 2 + 1, fill=LINE, outline="")
        c.create_text(80, 540, text="crewrota.pasindug.com", anchor="w", font=("Segoe UI Semibold", -24), fill=FG)
        c.create_text(760, 540, text="my Claude Code crew", anchor="e", font=("Segoe UI", -24), fill=MUTED)

        c.create_text(840, 98, text=day_label(time.localtime()), anchor="w", font=("Segoe UI Semibold", -28), fill=FG)
        c.create_rectangle(840, 136, 1120, 138, fill=LINE, outline="")
        c.create_text(840, 172, text="TOKENS USED", anchor="w", font=("Segoe UI Semibold", -20), fill=MUTED)
        c.create_text(836, 232, text=compact(self.tokens.total), anchor="w", font=("Segoe UI Semibold", -76), fill=FG)
        c.create_text(840, 290, text="incl. cache", anchor="w", font=("Segoe UI", -24), fill=MUTED)
        c.create_text(840, 324, text=f"{compact(self.tokens.output)} out", anchor="w", font=("Segoe UI Semibold", -24), fill=FG)
        c.create_text(840, 540, text="npm i -g crewrota", anchor="w", font=("Consolas", -22), fill=BLUE)
        return c

    def start_drag(self, event):
        self.offset = (event.x, event.y)

    def drag(self, event):
        self.root.geometry(f"+{event.x_root - self.offset[0]}+{event.y_root - self.offset[1]}")

    def save_position(self, event):
        self.position_file.write_text(json.dumps({"x": self.root.winfo_x(), "y": self.root.winfo_y()}), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="crewrota's quota widget; start it with crew widget.")
    parser.add_argument("--home", required=True, help="the crewrota home, with members/<member>/quota.json")
    parser.add_argument("--config", required=True, help="crewrota's config.json, for the member order")
    parser.add_argument("--node", required=True, help="node, for Warm up all")
    parser.add_argument("--cli", required=True, help="crewrota's cli.js, for Warm up all")
    args = parser.parse_args()
    pid_file = Path(args.home) / "widget.pid"
    Path(args.home).mkdir(parents=True, exist_ok=True)
    pid_file.write_text(str(os.getpid()), encoding="utf-8")
    try:
        widget = Widget(args)
        widget.tokens.start()
        widget.tick()
        widget.watch_for_close()
        widget.root.mainloop()
    finally:
        pid_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
