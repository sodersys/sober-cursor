# sober-cursor

Draws a sharp custom cursor on top of Roblox running in [Sober](https://sober.vinegarhq.org), where custom `Mouse.Icon` cursors render blurry. It is only an overlay: it never touches Sober or Roblox, and doesn't read Sober's cache.

## Setup

1. Put Sober on XWayland, then restart it:

   ```sh
   flatpak override --user --socket=x11 --nosocket=wayland org.vinegarhq.Sober
   ```

   Sober's Flatpak prefers Wayland, where no other program can read the pointer position. `flatpak override --user --reset org.vinegarhq.Sober` undoes this, but it also puts Sober back on Wayland.

2. Install the dependencies (Python 3.11+):

   ```sh
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

3. Run it:

   ```sh
   ./sober-cursor
   ```

   `./sober-cursor --install` adds it to the app menu. `./sober-cursor --autostart` starts it at login; turn that off in System Settings > Autostart.

## Use

Click the tray icon to pick a cursor, add one, or turn the overlay on and off. F8 also toggles it while Sober is focused.

| Command | |
|---|---|
| `--toggle` | Toggle the running overlay |
| `--show` | Open or close the picker |
| `--quit` | Stop it |
| `--debug-focus` | Print the WM_CLASS of each window you focus |

**If F8 does nothing**, Sober has probably grabbed the keyboard. In System Settings > Keyboard > Shortcuts, add a command shortcut that runs `/path/to/sober-cursor --toggle`.

**If you see two cursors**, tick "Hide real cursor". This works for the system cursor. A cursor the game draws itself can't be hidden from outside.

## Downloading cursors

Enter an Image or Decal ID in the picker. Roblox requires a login for most assets, so you need an Open Cloud API key:

1. Create a key at <https://create.roblox.com/dashboard/credentials>.
2. Give it the `legacy-asset:manage` permission.
3. Paste it under "API key…", or set `ROBLOX_API_KEY`.

Without a key, use a PNG path instead. Downloads are kept in `~/.cache/sober-cursor/`. Never give this or any other tool your `.ROBLOSECURITY` cookie.

## Config

`~/.config/sober-cursor/config.json`. Restart after editing it by hand.

```json
{
  "hotkey": "F8",
  "match": "sober",
  "hide_real_cursor": false,
  "lock_on_right_drag": true,
  "selected": "default",
  "api_key": "",
  "cursors": {
    "default": 123456,
    "gun": {"id": 789012, "hotspot": [0, 0]},
    "local": "/home/me/cursor.png",
    "arrow": {"image": "arrow.png", "hotspot": [2, 2]}
  }
}
```

- `hotkey`: for example `F8` or `Ctrl+F8`. Empty turns it off.
- `match`: text to find in the focused window's WM_CLASS or process name. Sober's Flatpak ID always matches.
- `lock_on_right_drag`: keep the cursor still while you right-drag the camera.
- `hotspot`: `[x, y]` in image pixels. The default is the image centre.
- Images are drawn at their own size, never scaled.

## Limits

- The overlay trails the real pointer by about a frame.
- XWayland can't see the pointer leave for a Wayland window or the desktop. The overlay hides when the pointer stops within 24 px of an edge it could have left through, so it also hides if you park it there.
- With display scaling other than 100%, KWin may scale the overlay. Set "Legacy applications (X11)" to "Apply scaling themselves".
- First person and shift-lock aren't detected yet, and the cursor doesn't follow the game's own cursor changes yet.
