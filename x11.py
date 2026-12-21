"""X11 side: which window is focused, is it Sober, where is the pointer."""

import re
from pathlib import Path

from Xlib import X, XK, Xatom, display, error
from Xlib.ext import res

SOBER_APP_ID = "org.vinegarhq.Sober"


class X11Error(Exception):
    pass


def _ignore_error(err, request):
    """Async errors only mean a window vanished before we got to it."""


def connect():
    try:
        dpy = display.Display()
    except (error.DisplayError, error.XauthError, OSError) as exc:
        raise X11Error(f"No X11/XWayland display: {exc}") from exc
    dpy.set_error_handler(_ignore_error)
    return dpy


class Window:
    """Identity of a client window."""

    def __init__(self, dpy, wid):
        self.id = wid
        self.win = dpy.create_resource_object("window", wid)
        try:
            self.wm_class = self.win.get_wm_class() or ()
            self.title = self.win.get_wm_name()
            prop = self.win.get_full_property(
                dpy.intern_atom("_NET_WM_PID"), Xatom.CARDINAL)
        except error.XError:
            self.wm_class, self.title, prop = (), None, None
        self.wm_pid = prop.value[0] if prop and len(prop.value) else None
        self.pid = self._client_pid(dpy)
        self.process = self._process_name()
        self.flatpak_id = self._flatpak_id()

    def _client_pid(self, dpy):
        # _NET_WM_PID from a Flatpak is the PID inside its sandbox, which is
        # useless out here. The X server knows the real one.
        if not dpy.has_extension("X-Resource"):
            return None
        try:
            reply = dpy.res_query_client_ids(
                [{"client": self.id, "mask": res.LocalClientPIDMask}])
        except error.XError:
            return None
        return next((i.value[0] for i in reply.ids if len(i.value)), None)

    def _process_name(self):
        try:
            return Path(f"/proc/{self.pid}/comm").read_text().strip()
        except OSError:
            return None

    def _flatpak_id(self):
        try:
            cgroup = Path(f"/proc/{self.pid}/cgroup").read_text()
        except OSError:
            return None
        m = re.search(r"app-flatpak-(.+?)-\d+\.scope", cgroup)
        return m.group(1) if m else None

    def matches(self, needle):
        """True if this is Sober: by Flatpak app ID, WM_CLASS or process."""
        if self.flatpak_id == SOBER_APP_ID:
            return True
        names = [*self.wm_class, self.process or ""]
        return any(needle.lower() in n.lower() for n in names)

    def describe(self):
        return (f"window 0x{self.id:x}\n"
                f"  WM_CLASS     {self.wm_class or '(none)'}\n"
                f"  title        {self.title!r}\n"
                f"  _NET_WM_PID  {self.wm_pid}\n"
                f"  real PID     {self.pid}\n"
                f"  process      {self.process}\n"
                f"  flatpak      {self.flatpak_id}")


class Focus:
    """Tracks _NET_ACTIVE_WINDOW, and the size and hotkey of one target window.

    Two connections: `events` never makes round trips after setup, so nothing
    is left sitting in python-xlib's internal queue when its socket is idle.
    """

    def __init__(self):
        self.dpy = connect()
        self.events = connect()
        self.root = self.dpy.screen().root
        self._atom = self.dpy.intern_atom("_NET_ACTIVE_WINDOW")
        self.target = None
        self.size = (0, 0)
        self.origin = (0, 0)  # root position of the target's top-left
        self._frame = None
        self._hidden = False
        self._last_release = -1000
        self.events.screen().root.change_attributes(
            event_mask=X.PropertyChangeMask)
        self.events.flush()

    def fileno(self):
        return self.events.fileno()

    def active_window(self):
        """The focused X11 window, or None (e.g. a Wayland app is focused)."""
        try:
            prop = self.root.get_full_property(self._atom, Xatom.WINDOW)
        except error.XError:
            return None
        if not prop or not len(prop.value) or not prop.value[0]:
            return None
        return Window(self.dpy, prop.value[0])

    def set_target(self, window, keycode=None, modifiers=0):
        """Follow `window` (or None): its size, stacking frame and hotkey."""
        if self.target and (not window or window.id != self.target.id):
            old = self._remote(self.target)
            old.change_attributes(event_mask=0)
            if keycode:
                old.ungrab_key(keycode, X.AnyModifier)
        self.target = window
        if window:
            # The grab sits on Sober's window, so the key stays free for
            # every other app.
            new = self._remote(window)
            new.change_attributes(event_mask=X.StructureNotifyMask)
            if keycode:
                for locks in self._lock_combos():
                    new.grab_key(keycode, modifiers | locks, False,
                                 X.GrabModeAsync, X.GrabModeAsync)
            self.refresh_geometry()
        self.events.flush()

    def refresh_geometry(self):
        try:
            geo = self.target.win.get_geometry()
            self.size = (geo.width, geo.height)
            # The WM may wrap the window in a frame; find the root's child.
            frame = self.target.win
            while (parent := frame.query_tree().parent) not in (0, self.root):
                frame = parent
            self._frame = frame
        except error.XError:
            self.size, self._frame = (0, 0), None

    def pointer(self):
        """((x, y) on the root, is it over the target, is right held), or None."""
        try:
            p = self.target.win.query_pointer()
            over = (p.same_screen and 0 <= p.win_x < self.size[0]
                    and 0 <= p.win_y < self.size[1]
                    # Another X11 window may be on top. (Wayland windows don't
                    # show up here; see Controller.left_window.)
                    and self.root.query_pointer().child == self._frame)
        except error.XError:
            return None
        self.origin = (p.root_x - p.win_x, p.root_y - p.win_y)
        return (p.root_x, p.root_y), bool(over), bool(p.mask & X.Button3Mask)

    def drain(self):
        """Yield "focus", "geometry" or "hotkey" for pending events."""
        for _ in range(self.events.pending_events()):
            ev = self.events.next_event()
            if ev.type == X.PropertyNotify and ev.atom == self._atom:
                yield "focus"
            elif ev.type in (X.ConfigureNotify, X.ReparentNotify):
                yield "geometry"
            elif ev.type == X.KeyRelease:
                self._last_release = ev.time
            elif ev.type == X.KeyPress and ev.time - self._last_release > 2:
                # Auto-repeat sends release+press with the same timestamp.
                yield "hotkey"

    def warp(self, x, y):
        """Move the real pointer to (x, y) on the root.

        XWayland only honours this while the cursor is hidden, by locking the
        Wayland pointer over the focused window.
        """
        self.root.warp_pointer(x, y)
        self.dpy.flush()

    def skip_close_animation(self, wid):
        """Stop KWin fading the window out, which leaves a ghost cursor."""
        self.dpy.create_resource_object("window", wid).change_property(
            self.dpy.intern_atom("_KDE_NET_WM_SKIP_CLOSE_ANIMATION"),
            Xatom.CARDINAL, 32, [1])
        self.dpy.flush()

    def hide_system_cursor(self, hide):
        """XFixes hides the cursor over X11 windows; undone if we exit."""
        if hide == self._hidden or not self.dpy.has_extension("XFIXES"):
            return
        self.dpy.xfixes_query_version()
        (self.root.xfixes_hide_cursor if hide
         else self.root.xfixes_show_cursor)()
        self.dpy.flush()
        self._hidden = hide

    def parse_hotkey(self, text):
        """"Ctrl+F8" -> (keycode, modifier mask)."""
        mods = {"ctrl": X.ControlMask, "shift": X.ShiftMask,
                "alt": X.Mod1Mask, "super": X.Mod4Mask, "meta": X.Mod4Mask}
        *names, key = text.split("+")
        sym = XK.string_to_keysym(key) or XK.string_to_keysym(key.lower())
        code = self.dpy.keysym_to_keycode(sym) if sym else 0
        if not code or any(n.lower() not in mods for n in names):
            raise X11Error(f"Unknown hotkey: {text}")
        mask = 0
        for n in names:
            mask |= mods[n.lower()]
        return code, mask

    def _remote(self, window):
        return self.events.create_resource_object("window", window.id)

    @staticmethod
    def _lock_combos():
        # Grabs match modifiers exactly, so cover Caps Lock and Num Lock.
        return (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)
