"""Desktop studio, user preferences and background jobs."""

import base64
import effects
import math
import os
import shutil
import datetime
import json
import subprocess
import threading
import time
from pathlib import Path
from gi.repository import Gtk, Gdk, GLib, GdkPixbuf
from desktop_settings import CARDS, CHOICES, atomic_write, validate_settings
from scene_windows import SceneWindow
import services


def read(path, defaults):
    try:
        data = json.loads(path.read_text())
        return {
            key: data[key] if key in data and type(data[key]) is type(value) else value
            for key, value in defaults.items()
        }
    except (OSError, ValueError, TypeError):
        return defaults.copy()


class WidgetPreview(Gtk.DrawingArea):
    label = SceneWindow.label

    def __init__(self, app, kind):
        super().__init__()
        self.app, self.kind = app, kind
        self.area = self
        self.x = self.y = 0
        self.set_size_request(155, 84)
        self.connect("draw", self.paint)

    def paint(self, _, cr):
        width, height = self.get_allocated_width(), self.get_allocated_height()
        scale = min(width / 320, height / 156)
        cr.translate((width - 320 * scale) / 2, (height - 156 * scale) / 2)
        cr.scale(scale, scale)
        self.monitor = self.get_display().get_monitor(0)
        effects.card(
            self, cr, 320, 156, self.app.scene_palette(), time.monotonic(), self.app.scene_bass
        )


class Studio:
    def __init__(self, app, root):
        self.app = app
        self.root = root
        self.options = read(
            root / "studio.json",
            dict(city="", photo="", foreground="", folder="", rules={}, cover_search=False),
        )
        self.art_url = ""
        self.stats = read(root / "listening.json", dict(seconds=0, tracks=0))
        self.photo = None
        self.track = None
        self.listened = None
        self.metrics = services.Metrics()
        self.disk = shutil.disk_usage("/")
        self.forecast = "Ort wählen"
        self.windows = {}
        self.jobs = set()
        self.weather_at = self.check_at = self.route_at = self.rules_at = 0
        self.active_rule = None
        self.before_rule = None
        self.previews = []
        self.display_signals = [
            app.get_display().connect(signal, self.monitors_changed)
            for signal in ("monitor-added", "monitor-removed")
        ]
        self.timer = 0
        self.load_photo()

    def save(self):
        atomic_write(self.root / "studio.json", json.dumps(self.options).encode())

    def load_photo(self):
        for name in ("photo", "foreground"):
            image = None
            if self.options[name]:
                try:
                    image = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        self.options[name], 3840, 2160, True
                    )
                except GLib.Error:
                    pass
            setattr(self, name, image)
        if self.photo and not self.foreground:
            self.foreground = effects.split_foreground(self.photo)

    def job(self, key, fn, done):
        if key in self.jobs:
            return
        self.jobs.add(key)

        def finish(value, error):
            self.jobs.discard(key)
            if self.app.closing:
                return
            if error is not None:
                if key == "APT":
                    self.install.set_sensitive(False)
                    self.check_at = time.monotonic() + 600
                if key == "weather":
                    self.forecast = "Wetter nicht verfügbar"
                self.status.set_text(key + " · " + error[:110])
            else:
                done(value)

        def run():
            try:
                result = fn()
            except Exception as exc:
                GLib.idle_add(finish, None, str(exc))
            else:
                GLib.idle_add(finish, result, None)

        threading.Thread(target=run, daemon=True).start()

    def build(self):
        app = self.app
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin=24)
        heading = Gtk.Label(label="Desktop Studio", xalign=0)
        heading.get_style_context().add_class("title")
        outer.pack_start(heading, False, False, 0)
        book = Gtk.Notebook(scrollable=True, show_border=False)
        outer.pack_start(book, True, True, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, max_width_chars=68)
        outer.pack_end(self.status, False, False, 0)

        def tab(name):
            nonlocal content
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin=14)
            book.append_page(app.scroll_page(content), Gtk.Label(label=name))

        def group(title):
            nonlocal box
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
            box.get_style_context().add_class("card")
            content.pack_start(box, False, False, 0)
            label = Gtk.Label(label=title, xalign=0)
            label.get_style_context().add_class("section-title")
            box.pack_start(label, False, False, 0)

        def row(label, control):
            line = Gtk.Box(spacing=10)
            line.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
            line.pack_end(control, False, False, 0)
            box.pack_start(line, False, False, 0)

        def combo(label, key):
            row(label, app.combo(CHOICES[key], app.settings[key], key))

        def toggle(label, key):
            app.setting_toggle(box, label, key)

        def scale(label, key, low, high, step):
            widget = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
            widget.set_size_request(230, -1)
            widget.set_value(app.settings[key])
            widget.connect("value-changed", lambda control: app.change(key, control.get_value()))
            app.setting_controls.append((key, widget))
            row(label, widget)

        def file_option(key, caption, action):
            def picked(button):
                dialog = Gtk.FileChooserNative.new(caption, app, action, None, None)
                try:
                    if self.options[key]:
                        dialog.set_filename(self.options[key])
                    if dialog.run() != Gtk.ResponseType.ACCEPT:
                        return
                    self.options[key] = dialog.get_filename() or ""
                    self.save()
                    button.set_label(Path(self.options[key]).name[:30] or "…")
                    if key in ("photo", "foreground"):
                        self.load_photo()
                    else:
                        self.track = None
                finally:
                    dialog.destroy()

            button = app.button(Path(self.options[key]).name[:30] or "…", picked)
            button.get_accessible().set_name(caption)
            row(caption, button)
            return button

        content = box = None
        tab("Widgets")

        def tiles(keys):
            grid = Gtk.FlowBox(
                selection_mode=Gtk.SelectionMode.NONE,
                homogeneous=True,
                min_children_per_line=2,
                max_children_per_line=4,
                column_spacing=8,
                row_spacing=8,
            )
            content.pack_start(grid, False, False, 0)
            for key in keys:
                button = Gtk.ToggleButton()
                button.get_style_context().add_class("visualizer-tile")
                button.set_active(app.settings[key])
                button.connect("toggled", lambda widget, k=key: app.change(k, widget.get_active()))
                app.setting_controls.append((key, button))
                column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
                tile = WidgetPreview(app, key)
                self.previews.append(tile)
                column.add(tile)
                caption = {
                    "Track": "Now playing text",
                    "CD": "CD Player",
                    "Stats": "Hörstatistik",
                    "Disk": "Speicherplatz",
                    "Calendar": "Kalender",
                    "Weather": "Wetter",
                }.get(key, key)
                column.add(Gtk.Label(label=caption, xalign=0))
                button.add(column)
                grid.add(button)

        tiles(CARDS[:7])
        group("Musik")
        combo("Fluid", "fluid")
        toggle("Jetzt läuft", "queue_card")
        toggle("Desktop-Lyrics", "detached_lyrics")
        tiles(CARDS[7:])
        group("Desktop")
        toggle("Glasfläche", "glass")
        combo("Systemmonitor", "system_view")
        city = Gtk.Entry(text=self.options["city"], placeholder_text="Amsterdam")

        def change_city(*_):
            self.options["city"] = city.get_text().strip()
            self.save()
            self.weather_at = 0
            self.forecast = "…"
            app.change("Weather", True)

        row("Wetter · Open-Meteo", city)
        box.add(app.button("Ort übernehmen", change_city))
        tab("Effekte")
        group("Hintergrund")
        combo("Szene", "wall")
        file_option("photo", "Eigenes Bild", Gtk.FileChooserAction.OPEN)
        foreground_picker = file_option("foreground", "Vordergrund (PNG)", Gtk.FileChooserAction.OPEN)

        def reset_foreground(*_):
            foreground_picker.set_label("…")
            self.options["foreground"] = ""
            self.save()
            self.load_photo()

        box.add(app.button("Vordergrund automatisch erkennen", reset_foreground))
        toggle("Span · alle Monitore", "span")
        toggle("Mood Sync · Albumfarben", "album_colours")
        group("Licht & Bewegung")
        toggle("Screen Glow", "edge_glow")
        combo("Randstil", "edge_style")
        toggle("Spektrum am unteren Bildschirmrand", "panel_spectrum")
        combo("Cursor Trail", "pointer")
        tab("Uhr")
        group("Desktop-Uhr")
        toggle("Uhr anzeigen", "clock_visible")
        for label, key in [
            ("Stil", "clock_style"),
            ("Ebene", "clock_placement"),
            ("Schrift", "clock_font"),
            ("Datum", "clock_date"),
            ("Farbe", "clock_colour"),
        ]:
            combo(label, key)
        for key in ("clock_first", "clock_last"):
            button = Gtk.ColorButton()
            colour = Gdk.RGBA()
            colour.parse(app.settings[key])
            button.set_rgba(colour)

            def picked(widget, k=key):
                rgba = widget.get_rgba()
                app.change(
                    k,
                    "#%02x%02x%02x" % tuple(round(255 * c) for c in (rgba.red, rgba.green, rgba.blue)),
                )

            button.connect("color-set", picked)
            app.setting_controls.append((key, button))
            row("A" if key == "clock_first" else "B", button)
        for label, key in [
            ("24 h", "clock_24"),
            ("Sekunden", "clock_seconds"),
            ("Fett", "clock_bold"),
            ("Schatten", "clock_shadow"),
            ("Leuchten", "clock_glow"),
        ]:
            toggle(label, key)
        scale("Größe", "clock_scale", 0.5, 2, 0.05)
        scale("Deckkraft", "clock_alpha", 0.1, 1, 0.05)
        scale("Zeichenabstand", "clock_spacing", -3, 12, 1)
        tab("Profile")
        group("Layout")
        self.code = Gtk.Entry(placeholder_text="Sonora-Code")
        box.add(self.code)
        row("Code", app.button("Erstellen", self.export_code))
        box.add(app.button("Code laden", self.import_code))
        row("JSON", app.button("Speichern", lambda *_: self.file(True)))
        box.add(app.button("Datei laden", lambda *_: self.file(False)))
        group("Automatisierung")
        self.rules = Gtk.Label(xalign=0, wrap=True)
        box.add(self.rules)
        self.rule_input = Gtk.Entry(placeholder_text="18:00 / firefox")
        self.rule_profile = Gtk.ComboBoxText()
        self.rule_profile.sonora_verbatim = True

        def profiles(*_):
            self.rule_profile.remove_all()
            for name in app.profiles.list():
                self.rule_profile.append(name, name)
            self.rule_profile.set_active(0)

        self.rule_profile.connect("map", profiles)
        row("Profil", self.rule_profile)
        row("Uhrzeit oder Prozessname", self.rule_input)
        row("Regel", app.button("Hinzufügen", self.add_rule))
        box.add(app.button("Regeln löschen", self.clear_rules))
        self.show_rules()
        tab("System")
        group("Audio")
        self.meter = Gtk.LevelBar()
        box.add(self.meter)
        self.sources = Gtk.ComboBoxText()
        self.sources.sonora_verbatim = True
        box.add(self.sources)
        row("Audioquelle", app.button("Aktualisieren", self.sources_refresh))
        box.add(app.button("Quelle verwenden", self.choose_source))
        self.sources.connect("map", self.sources_refresh)
        group("Cover")
        online = Gtk.CheckButton(label="Fehlende Cover über iTunes und Deezer suchen")
        online.set_active(self.options["cover_search"])

        def cover_search(widget):
            self.options["cover_search"] = widget.get_active()
            self.art_url = ""
            self.track = None
            self.save()

        online.connect("toggled", cover_search)
        box.add(online)
        group("Lyrics")
        file_option("folder", "LRC / TXT", Gtk.FileChooserAction.SELECT_FOLDER)
        group("Strg + Alt + M  ·  Strg + Alt + F")
        if "COSMIC" in os.environ.get("XDG_CURRENT_DESKTOP", ""):

            def bind(enable):
                try:
                    services.cosmic_shortcuts(self.root, enable)
                    self.status.set_text("COSMIC · OK")
                except (OSError, ValueError) as error:
                    self.status.set_text(str(error))

            row("COSMIC", app.button("Global aktivieren", lambda *_: bind(True)))
            box.add(app.button("Globale Kürzel entfernen", lambda *_: bind(False)))
        else:
            box.add(
                Gtk.Label(label="sonora --toggle-widget   /   sonora --fullscreen", selectable=True)
            )
        group("Sonora 0.9.0")
        toggle("Bei Überdeckung pausieren", "pause_covered")
        toggle("Beim Schließen im Tray weiterlaufen", "background_mode")
        self.version = Gtk.Label(xalign=0, wrap=True, max_width_chars=60)
        box.add(self.version)
        box.add(app.button("APT-Updates prüfen", self.check))
        self.install = app.button("Update installieren", self.upgrade)
        self.install.set_sensitive(False)
        box.add(self.install)
        box.add(app.button("Beenden", lambda *_: app.destroy()))
        return outer

    def sources_refresh(self, *_):
        def display(items):
            self.sources.remove_all()
            for key, name in items.items():
                self.sources.append(key, name[:55])
            if not self.sources.set_active_id(self.app.settings["source"]):
                self.sources.set_active(0)

        self.job("Audio", services.available_sources, display)

    def choose_source(self, *_):
        selected = self.sources.get_active_id()
        if selected is not None:
            self.app.change("source", selected)
            self.reconnect()

    def reconnect(self):
        from audio_engine import Audio

        if not self.app.demo:
            self.app.audio.stop()
            self.app.audio = Audio(self.app.settings["source"])

    def check(self, *_):
        self.check_at = time.monotonic() + 14400

        def done(result):
            self.version.set_text(result[0])
            self.install.set_sensitive(result[1])
            if result[1] and not self.app.full:
                dialog = Gtk.MessageDialog(transient_for=self.app, text="Sonora · Update verfügbar")
                dialog.format_secondary_text(result[0])
                dialog.add_button("Später", Gtk.ResponseType.CANCEL)
                dialog.add_button("Systempaket aktualisieren", Gtk.ResponseType.OK)

                def respond(widget, response):
                    widget.destroy()
                    if response == Gtk.ResponseType.OK:
                        self.upgrade()

                dialog.connect("response", respond)
                dialog.show_all()
            if result[1]:
                self.app.tray.set_tooltip_text("Sonora · Update verfügbar")

        self.job("APT", services.update_info, done)

    def upgrade(self, *_):
        self.install.set_sensitive(False)

        def install():
            subprocess.run(
                ["pkexec", "/usr/bin/apt-get", "install", "--only-upgrade", "-y", "sonora"], check=True
            )

        def restart(_):
            executable = Path("/usr/lib/sonora/run.sh")
            if executable.is_file() and Path(__file__).parent == executable.parent:
                self.app.destroy()
                os.execl(str(executable), str(executable))
            else:
                self.version.set_text("Systempaket aktualisiert · /usr/bin/sonora")

        self.job("APT", install, restart)

    def layout(self):
        settings = validate_settings(self.app.settings)
        settings.pop("source")
        settings.pop("player")
        return json.dumps({"version": 1, "settings": settings}, ensure_ascii=False).encode()

    def export_code(self, *_):
        self.code.set_text("SONORA1-" + base64.urlsafe_b64encode(self.layout()).decode())
        self.code.select_region(0, -1)

    def import_code(self, *_):
        try:
            code = self.code.get_text().strip()
            if not code.startswith("SONORA1-") or len(code) > 24000:
                raise ValueError("Ungültiger Code")
            self.decode(base64.b64decode(code[8:], altchars=b"-_", validate=True))
        except ValueError as exc:
            self.status.set_text(str(exc))

    def decode(self, raw):
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("version") != 1 or "settings" not in data:
            raise ValueError("Ungültiges Layout")
        settings = validate_settings(data["settings"])
        # A shared layout must never select someone else's capture device.
        settings["source"] = self.app.settings["source"]
        settings["player"] = self.app.settings["player"]
        self.apply(settings)
        self.status.set_text("Layout geladen")

    def file(self, save):
        dialog = Gtk.FileChooserNative.new(
            "Sonora",
            self.app,
            Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN,
            None,
            None,
        )
        if save:
            dialog.set_current_name("Sonora.json")
            dialog.set_do_overwrite_confirmation(True)
        try:
            if dialog.run() == Gtk.ResponseType.ACCEPT:
                path = Path(dialog.get_filename())
                if save:
                    atomic_write(path, self.layout())
                else:
                    with path.open("rb") as stream:
                        data = stream.read(16385)
                    if len(data) > 16384:
                        raise ValueError("Layout > 16 KiB")
                    self.decode(data)
        except (ValueError, OSError) as exc:
            self.status.set_text(str(exc))
        finally:
            dialog.destroy()

    def apply(self, settings):
        app = self.app
        source = app.settings["source"]
        app.settings.update(settings)
        for win in app.scene_windows.values():
            win.destroy()
        app.scene_windows.clear()
        if app.widget_window:
            app.widget_window.destroy()
        if app.clock_window:
            app.clock_window.destroy()
        for key in ("fps", "opacity", "ring_enabled", "clock_visible"):
            app.change(key, settings[key])
        if source != settings["source"]:
            self.reconnect()
        self.sync()

    def show_rules(self):
        self.rules.set_text(
            "\n".join(f"{key}  →  {value}" for key, value in self.options["rules"].items())
        )

    def add_rule(self, *_):
        import re

        key = self.rule_input.get_text().strip()
        profile = self.rule_profile.get_active_id()
        if not profile or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d|[\w.+-]+", key):
            self.status.set_text("Profil und Uhrzeit (HH:MM) oder Prozessname wählen")
            return
        self.options["rules"][key] = profile
        self.save()
        self.active_rule = None
        self.show_rules()

    def clear_rules(self, *_):
        self.options["rules"].clear()
        self.save()
        self.show_rules()
        if self.before_rule:
            self.apply(self.before_rule)
        self.active_rule = self.before_rule = None

    def automate(self):
        rules = self.options["rules"]
        processes = set()
        if any(":" not in key for key in rules):
            for file in Path("/proc").glob("[0-9]*/comm"):
                try:
                    processes.add(file.read_text().strip())
                except (OSError, UnicodeError):
                    continue
        times = sorted(key for key in rules if ":" in key)
        now = datetime.datetime.now().strftime("%H:%M")
        timed = max((key for key in times if key <= now), default=times[-1] if times else None)
        chosen = next((key for key in rules if key in processes), timed)
        if chosen == self.active_rule:
            return
        if chosen:
            settings = self.app.profiles.load(rules[chosen])
            if self.before_rule is None:
                self.before_rule = self.app.settings.copy()
            self.apply(settings)
        elif self.before_rule:
            self.apply(self.before_rule)
            self.before_rule = None
        self.active_rule = chosen

    def monitors_changed(self, *_):
        if not self.app.closing:
            self.sync()
            self.app.sync_scene()

    def sync(self):
        app = self.app
        s = app.settings
        display = app.get_display()
        wanted = {}
        if not app.closing:
            for i in range(display.get_n_monitors()):
                monitor = display.get_monitor(i)
                if s["span"] or (i == 0 and s["wall"] != "Off"):
                    wanted["wall", i] = monitor
                if s["pointer"] != "Off":
                    wanted["pointer", i] = monitor
        for key, window in list(self.windows.items()):
            if wanted.get(key) != window.monitor:
                self.windows.pop(key).destroy()
        for key in wanted.keys() - self.windows.keys():
            self.windows[key] = SceneWindow(app, key[0], wanted[key])
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = 0 if app.closing else GLib.timeout_add(round(1000 / min(30, s["fps"])), self.tick)
        if app.closing:
            for handler in self.display_signals:
                display.disconnect(handler)
            self.display_signals.clear()
        if app.closing and not app.demo:
            atomic_write(self.root / "listening.json", json.dumps(self.stats).encode())

    def tick(self):
        if self.app.closing:
            return False
        if not self.windows and not self.meter.get_mapped() and not self.previews[0].get_mapped():
            return True
        peak = float(self.app.audio.levels.max())
        if not self.app.scene_timer:
            self.app.scene_bass = min(1.0, math.sqrt(float(self.app.audio.levels[:14].mean())) * 4)
        if self.previews[0].get_mapped():
            for tile in self.previews:
                tile.queue_draw()
        if self.meter.get_mapped():
            self.meter.set_value(min(1, peak**0.5 * 3))
        for window in self.windows.values():
            if not window.covered or not self.app.settings["pause_covered"]:
                window.area.queue_draw()
        return True

    def cover(self, url, media):
        if url or self.app.demo or not self.options["cover_search"]:
            return url
        if not self.art_url and media.playing and "cover" not in self.jobs:
            track = self.track

            def ready(value):
                if track == self.track:
                    self.art_url = value or "-"

            self.art_url = "-"
            self.job("cover", lambda: services.cover_url(*track), ready)
        return "" if self.art_url == "-" else self.art_url

    def refresh(self, media):
        app = self.app
        s = app.settings
        now = time.monotonic()
        track = (media.title, media.artist)
        if track != self.track:
            self.track = track
            self.art_url = ""
            if app.lyrics_key != track:
                data = services.offline(self.root, track, self.options["folder"])
                if data:
                    app.set_lyrics(data)
        if s["Stats"] and media.playing and not app.demo:
            self.stats["seconds"] += 1
            if track != self.listened:
                self.stats["tracks"] += 1
                self.listened = track
            if self.stats["seconds"] % 30 == 0:
                atomic_write(self.root / "listening.json", json.dumps(self.stats).encode())
        if s["Disk"] or self.previews[-1].get_mapped():
            self.disk = shutil.disk_usage("/")
        if s["System"] or self.previews[-2].get_mapped():
            self.job("System", self.metrics.sample, lambda _: None)
        if s["Weather"] and self.options["city"] and now > self.weather_at:
            self.weather_at = now + 1200
            self.job(
                "weather",
                lambda: services.weather(self.options["city"]),
                lambda value: setattr(self, "forecast", value),
            )
        if self.options["rules"] and now > self.rules_at:
            self.rules_at = now + 3
            try:
                self.automate()
            except (OSError, ValueError) as exc:
                self.status.set_text(str(exc))
        if app.demo:
            return
        if now > self.check_at:
            self.check()
        if now > self.route_at and (not s["source"] or s["source"].startswith("app:")):
            self.route_at = now + 3
            audio = app.audio

            def route(result):
                if (
                    audio is app.audio
                    and result[0]
                    and (audio.stopped.is_set() or result != audio.route)
                ):
                    self.reconnect()

            self.job("Audio route", lambda: services.resolve(audio.source), route)
