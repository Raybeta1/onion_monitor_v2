#!/usr/bin/env python3
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gio, GLib
import re

APP_FILTER = re.compile(r"Pomodoro", re.I)  # listens only to apps matching this

def on_notify(connection, sender, path, interface, signal, params):
    app_name = params[0]
    summary = params[3]
    body = params[4]
    if not APP_FILTER.search(app_name):
        return
    win = Gtk.Window(title=summary)
    win.set_default_size(300, 60)
    label = Gtk.Label(label=body)
    label.set_line_wrap(True)
    win.add(label)
    win.show_all()
    win.connect("delete-event", lambda *a: win.destroy())

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
bus.signal_subscribe(
    None, "org.freedesktop.Notifications", "Notify", None,
    None, Gio.DBusSignalFlags.NONE, on_notify
)

Gtk.main()

