"""sober-cursor: draws a sharp custom cursor over Roblox running in Sober."""

import argparse
import configparser
import ctypes.util
import os
import select
import socket
import sys
from pathlib import Path

import x11
from config import APP, HERE, Config, ConfigError
from config import PATH as CONFIG_PATH

SOCKET = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / f"{APP}.sock"
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
OVERRIDES = [Path("/var/lib/flatpak/overrides") / x11.SOBER_APP_ID,
             DATA / "flatpak/overrides" / x11.SOBER_APP_ID]
FIX = f"flatpak override --user --socket=x11 --nosocket=wayland {x11.SOBER_APP_ID}"


def send_command(command):
    """Send a command to the running instance. False if there is none."""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(1)
        try:
            s.connect(str(SOCKET))
            s.sendall(command.encode())
        except OSError:
            return False
    return True


def sober_on_wayland():
    """True if Flatpak will start Sober on Wayland, where we can't see it.

    Sober's manifest allows Wayland and only falls back to X11, so this holds
    unless an override takes Wayland away.
    """
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False  # X11 session
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(OVERRIDES)  # the user's overrides win
    except configparser.Error:
        return False
    return "!wayland" not in parser.get("Context", "sockets", fallback="").split(";")


def debug_focus(config):
    """Print the identity of each X11 window that gets focus."""
    focus = x11.Focus()
    print("Focus Sober. Ctrl+C to stop.", flush=True)
    last = object()
    while True:
        window = focus.active_window()
        wid = window and window.id
        if wid != last:
            last = wid
            if window:
                print(f"{window.describe()}\n"
                      f"  is Sober     {window.matches(config.match)}", flush=True)
            else:
                print("no X11 window focused", flush=True)
        select.select([focus], [], [])
        list(focus.drain())


def install(folder):
    """Add a desktop entry: an app menu item, or a login item."""
    path = folder / f"{APP}.desktop"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[Desktop Entry]\nType=Application\nName=Sober Cursor\n"
                    f'Exec="{HERE / APP}"\nIcon={HERE / "examples" / "crosshair.png"}\n'
                    "Categories=Utility;\n")
    print(f"Created {path}")


def main():
    parser = argparse.ArgumentParser(prog=APP, description="Sharp cursor overlay for Sober")
    group = parser.add_mutually_exclusive_group()
    for flag, text in (("toggle", "toggle the running overlay"),
                       ("show", "open or close the cursor picker"),
                       ("quit", "stop the running overlay"),
                       ("debug-focus", "print the focused window's WM_CLASS"),
                       ("install", "add an app menu entry"),
                       ("autostart", "start at login")):
        group.add_argument(f"--{flag}", action="store_true", help=text)
    args = parser.parse_args()

    command = next((c for c in ("toggle", "show", "quit") if getattr(args, c)), None)
    try:
        if command:
            if not send_command(command):
                sys.exit("Not running.")
            return
        if args.install:
            install(DATA / "applications")
            return
        if args.autostart:
            install(CONFIG_PATH.parents[1] / "autostart")
            return
        if not args.debug_focus and send_command("ping"):
            sys.exit("Already running.")

        x11.connect().close()  # clear error before Qt aborts without one
        on_wayland = sober_on_wayland()
        if on_wayland:
            print("Warning: Sober will start on Wayland, where the overlay can't work.\n"
                  f"Run this, then restart Sober:\n  {FIX}", file=sys.stderr)
        config = Config()
        if args.debug_focus:
            debug_focus(config)
        if not ctypes.util.find_library("xcb-cursor"):
            sys.exit(f"{APP}: libxcb-cursor is missing (Debian/Ubuntu: libxcb-cursor0, "
                     "Fedora/Arch: xcb-util-cursor)")

        # Force XWayland, and make one Qt pixel equal one X11 pixel.
        os.environ["QT_QPA_PLATFORM"] = "xcb"
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        os.environ.pop("QT_SCALE_FACTOR", None)
        import app
        sys.exit(app.run(config, SOCKET,
                         "Sober is on Wayland. See README." if on_wayland else ""))
    except (ConfigError, x11.X11Error) as exc:
        sys.exit(f"{APP}: {exc}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
