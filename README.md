# sober-cursor

Sharp custom cursors for Roblox on Linux.

When you play Roblox through [Sober](https://sober.vinegarhq.org), custom cursors look blurry. sober-cursor draws a sharp one on top of the game, from a Roblox asset ID or any PNG.

It is only an overlay. It never modifies, injects into or reads memory from Sober or Roblox. It isn't affiliated with Roblox or Sober.

## Features

- Draws the cursor at its original size, with no scaling
- Click-through, and only visible while Sober is focused
- Tray icon for picking and adding cursors
- Downloads cursors by Image or Decal ID
- Holds your real pointer still while you right-drag the camera
- Close to no CPU use when you're not playing

## Requirements

- Sober from Flathub
- Python 3.10 or newer
- `libxcb-cursor`. Debian/Ubuntu: `sudo apt install libxcb-cursor0 python3-venv`. Fedora/Arch: the package is `xcb-util-cursor`.

It is developed and tested on KDE Plasma (Wayland). Other desktops may work, but are untested. GNOME has no tray by default, so open the picker there with `./sober-cursor --show`.

## Install

1. **Switch Sober to X11**, then restart it:

   ```sh
   flatpak override --user --socket=x11 --nosocket=wayland org.vinegarhq.Sober
   ```

   Sober normally uses Wayland, which doesn't let other programs see where the pointer is. You can skip this in an X11 session.

2. **Download and run** sober-cursor:

   ```sh
   git clone https://github.com/sodersys/sober-cursor.git
   cd sober-cursor
   ./sober-cursor
   ```

   The first run installs what it needs into a `.venv` folder next to it.

3. **Optional:** add it to your app menu, or start it at login:

   ```sh
   ./sober-cursor --install
   ./sober-cursor --autostart
   ```

   If you move the folder later, run these again.

## Use

Click the crosshair icon in your tray. From there you can pick a cursor, add one, or turn the overlay off. **F8** also toggles it while you're in the game.

| Command | What it does |
|---|---|
| `./sober-cursor` | Start |
| `./sober-cursor --toggle` | Turn the overlay on or off |
| `./sober-cursor --show` | Open or close the picker |
| `./sober-cursor --quit` | Stop |
| `./sober-cursor --debug-focus` | Show details of each window you focus |

## Add cursors from Roblox

Type an Image or Decal ID into the picker and click **Add**. Roblox only allows most downloads with an API key, which is free:

1. Go to [Creator Dashboard > API keys](https://create.roblox.com/dashboard/credentials) and create a key.
2. Give it the `legacy-asset:manage` permission.
3. Click **API key…** in the picker and paste it.

The key is saved in your config file, which only your user account can read, and is only sent to Roblox. Treat it like a password. sober-cursor never needs your `.ROBLOSECURITY` cookie, so don't give it to any tool that asks.

No key? Type the path of a PNG file instead.

## Troubleshooting

**No cursor appears.** Check that you did step 1 and restarted Sober. Then run `./sober-cursor --debug-focus` and click into the game. It should say `is Sober     True`. If it says no X11 window is focused, Sober is still on Wayland.

**There are two cursors.** Tick **Hide real cursor** in the picker. This can't hide a cursor that the game draws itself.

**F8 does nothing.** Another program may be using the key. Change `hotkey` in the config, or add a shortcut in your desktop's settings that runs `sober-cursor --toggle` with its full path.

**The cursor points at the wrong spot.** The image centre is used by default. Set a `hotspot` in the config.

**It looks blurry with display scaling.** In KDE's display settings, set "Legacy applications (X11)" to "Apply scaling themselves".

## Config

Settings are in `~/.config/sober-cursor/config.json`. Restart sober-cursor after editing it.

```json
{
  "hotkey": "F8",
  "match": "sober",
  "hide_real_cursor": false,
  "lock_on_right_drag": true,
  "lock_real_cursor": true,
  "selected": "default",
  "api_key": "",
  "cursors": {
    "default": "builtin:crosshair",
    "from roblox": 123456,
    "with hotspot": {"id": 789012, "hotspot": [0, 0]},
    "from file": "/home/me/cursor.png",
    "file and hotspot": {"image": "arrow.png", "hotspot": [2, 2]}
  }
}
```

| Setting | Meaning |
|---|---|
| `hotkey` | For example `F8` or `Ctrl+F8`. Empty turns it off. |
| `match` | Text to look for in the game window's class or process name |
| `hide_real_cursor` | Hide the system cursor while ours is drawn |
| `lock_on_right_drag` | Keep the cursor still while you turn the camera |
| `lock_real_cursor` | Also hold the real pointer there. Needs `lock_on_right_drag`. |
| `hotspot` | The pixel that clicks, as `[x, y]` from the image's top left |

You can also set the API key with the `ROBLOX_API_KEY` environment variable. Downloaded images are kept in `~/.cache/sober-cursor/`.

## Known limits

- The cursor trails your real pointer by about a frame.
- The cursor isn't locked in place for shift-lock or first person, only while right-dragging.
- It doesn't switch cursors when the game does.
- It hides if you leave the pointer still within 24 px of a screen edge that leads to another monitor.

## Uninstall

```sh
./sober-cursor --quit
rm -f ~/.local/share/applications/sober-cursor.desktop ~/.config/autostart/sober-cursor.desktop
rm -rf ~/.config/sober-cursor ~/.cache/sober-cursor
flatpak override --user --reset org.vinegarhq.Sober
```

Then delete the folder. The last command clears all of your own overrides for Sober, so skip it if you have others.

## License

[MIT](LICENSE)
