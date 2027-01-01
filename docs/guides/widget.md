---
title: "Keep usage on your desktop with the widget"
description: "Open the crewrota widget, a small always-on-top window with every member's usage bars, today's tokens, a warm-up button and a share button."
sidebar:
  order: 5
---

`crew widget` opens a small always-on-top window with every member's 5-hour and week bars.
`crew widget close` closes it, and on Windows `crew widget startup on` opens it at every login.
It needs Python 3 with Tk; the python.org installer includes both.

![The crewrota widget: every member's bars with reset times, today's tokens, the clock, a warm-up button and a music link](../images/crew-widget.png)

## Open it

```sh
crew widget
```

```text
[OK] The widget is open. Its bolt warms up every member; right-click it to refresh or quit; close it with: crew widget close
```

If it is already open: `[i] The widget is already open. Close it with: crew widget close`

The widget runs on its own, so you can close the terminal.
Drag it anywhere; it remembers its place.

## What it shows

- **One row per member**, with its 5-hour and week bars, each with a percentage and its reset time. The colours match `crew quota`: green under 60%, amber from 60%, red from 80%.
- **A thin blue Fable bar** under the week bar, with `F N%` beside it, for a member whose plan reports a weekly Fable figure. A member without one draws as before.
- **The age of the readings** in the title row, as `read HH:MM` for the newest reading, or `no readings yet`.
- **Dimmed rows** for a member whose last reading is more than 6 hours old.
- **Today's tokens** across the crew in the footer, summed from every member's session transcripts, with the output tokens beside them.
- **The clock**, a **share** button, a **music** button that opens a coding-music stream on YouTube, and a **bolt** button.

It only reads: the bars come from each member's `quota.json`, the same file `crew quota` and `crew list` read.
It redraws every 30 seconds, and at once when a newer reading lands.

## Warm up every member

The bolt button, or **Warm up all** in the right-click menu, runs `crew warmup`.
That sends each member one short Haiku message, which starts its 5-hour window if none is running; it is the only crewrota command that sends a message.
The title row shows `warming up...` until it is done.

## Share your crew's usage

The share button in the footer, left of the music button, or **Share usage...** in the right-click menu, draws a 1200 x 630 card of your crew (since 2.1.2).
The card shows each member, numbered, with its name and its 5-hour and week bars, the date, and the tokens used that day with `incl. cache` and the output tokens under the total.
It shows member names as they are, so name your members with that in mind before you post one.

| Platform | What one click does |
|---|---|
| Windows | Copies the card to the clipboard as an image, saves it as `share/crewrota-YYYY-MM-DD.png` with a one-line caption beside it as `share/crewrota-YYYY-MM-DD.txt`, and the title row shows `card copied` |
| macOS and Linux | Copies the caption and saves it as `share/crewrota-YYYY-MM-DD.txt`; the title row shows `text copied`. The card comes later |

The caption reads `My Claude Code crew on Mon 30 Nov: 184.3M tokens (920k out) across 3 members. crewrota.pasindug.com`, with your own figures.
There is one pair of files per day; a second share on the same day replaces it.
Before the first token count is done, the title row shows `still counting` and nothing is shared; if the card cannot be made, it shows `share failed` and the caption is still saved.
The card is drawn on your machine with Python's standard library and nothing is uploaded.

## Right-click menu

| Item | What it does |
|---|---|
| Share usage... | Same as the share button |
| Warm up all | Runs `crew warmup` for every member |
| Refresh | Redraws from the latest readings |
| Quit | Closes the widget |

## Close it

```sh
crew widget close
```

| Result | Output | Exit code |
|---|---|---|
| Closed | `[OK] Closed the widget.` | 0 |
| Not open | `[i] The widget is not open.` | 0 |
| Still open after 5 seconds | `[!] The widget did not close within 5 seconds. Right-click it and pick Quit.` | 1 |

## Open it at login (Windows)

```powershell
crew widget startup on
crew widget startup off
```

```text
[OK] The widget no longer opens at login.
```

`on` adds `crewrota widget.lnk` to your Startup folder (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`); `off` removes it.
On macOS and Linux it stops with `Opening the widget at login is Windows-only for now; macOS gets a menu bar item later.`
On macOS, use the [menu bar plugin](macos-menu-bar.md) instead.

## Python

| Platform | crewrota looks for |
|---|---|
| Windows | `pythonw`, then `pyw`, so no console window opens |
| macOS and Linux | `python3` |

Set `CREWROTA_PYTHON` to the full path of another Python to use that one.
With none found: `The widget needs Python 3 with Tk (the python.org installer includes both). Install it, then try again.`
crewrota checks only that Python is there: if Python has no Tk, the command still reports the widget open, but no window appears.
Check that your Python can `import tkinter`.

> **Beta:** on macOS and Linux crewrota starts the widget with `python3` the same way, but it has not yet been tested there by hand.

## Files it uses

All in your crew home (`~/.crewrota` by default):

| File | What it holds |
|---|---|
| `widget.pid` | The widget's process id while it is open |
| `widget.json` | Its saved position |
| `widget.close` | Written by `crew widget close` to ask it to quit |
| `share/` | The cards and captions the share button saves, one pair per day |

## Related

- [Check every member's usage](usage-and-quota.md)
- [Usage commands, in full](../reference/usage.md)
- [Show usage in the macOS menu bar](macos-menu-bar.md)
- Blog post: [Share your Claude Code usage as an image](https://crewrota.pasindug.com/blog/share-claude-code-usage/)
