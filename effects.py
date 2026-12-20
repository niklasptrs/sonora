"""Audio-driven Cairo effects shared by previews and desktop surfaces."""

import math
import time
from collections import deque
from math import sin, cos, tau, pi
import cairo
import numpy as np
from gi.repository import Gdk, GdkPixbuf, GLib


def stroke(cr, points):
    for x, y in points:
        cr.line_to(x, y)
    cr.stroke()


def disc(cr, x, y, r):
    cr.arc(x, y, r, 0, tau)
    cr.fill()


def halo(cr, x, y, r, colour, alpha):
    field = cairo.RadialGradient(x, y, 0, x, y, r)
    field.add_color_stop_rgba(0, *colour, alpha)
    field.add_color_stop_rgba(1, *colour, 0)
    cr.set_source(field)
    disc(cr, x, y, r)


def render(view, cr, style, w, h, p, v, wave, t, b):
    cr.save()
    cr.translate(w / 2, h / 2)
    unit = min(w, h) / 2
    cr.scale(unit, unit)
    cr.set_line_width(0.018)
    cr.set_source_rgb(*p[0])
    if style == "Orb":
        halo(cr, 0, 0, 0.98, p[1], 0.45 + b * 0.4)
        for i in range(24):
            a = i * pi / 24 + t * 0.4
            cr.set_source_rgba(*p[i % 3], 0.65)
            stroke(
                cr,
                (
                    (
                        0.74 * cos(u) * sin(a) + 0.11 * sin(3 * u + t) * b,
                        0.74 * sin(u) + 0.14 * v[i % len(v)] * cos(4 * u + a),
                    )
                    for u in np.linspace(0, tau, 65)
                ),
            )
    elif style == "Vinyl":
        cr.set_source_rgb(0.05, 0.05, 0.08)
        disc(cr, 0, 0, 0.88)
        for i in range(22):
            cr.set_source_rgba(*p[i % 3], 0.15 + 0.4 * v[i % len(v)])
            cr.arc(0, 0, 0.34 + i * 0.024, t * 0.9 + i * 0.03, t * 0.9 + i * 0.03 + 5.9)
            cr.stroke()
        cr.set_source_rgb(*p[1])
        disc(cr, 0, 0, 0.32)
        cr.rotate(t)
        if view.app.cover:
            view._cover(cr, -0.3, -0.3, 0.6, circular=True)
        cr.set_source_rgb(0.08, 0.08, 0.13)
        disc(cr, 0, 0, 0.05)
    elif style in ("Waterfall", "Terrain"):
        if not hasattr(view, "history"):
            view.history = deque(maxlen=22)
        view.history.appendleft(v.copy())
        for row, levels in enumerate(view.history):
            y = 0.78 - row * 0.068
            if style == "Waterfall":
                for i, value in enumerate(levels[::2]):
                    step = 2.4 / len(levels[::2])
                    cr.set_source_rgba(*p[min(2, int(value * 3))], 0.06 + 0.94 * value)
                    cr.rectangle(-1.2 + i * step, y, step, 0.065)
                    cr.fill()
            else:
                cr.set_source_rgba(*p[row // 8], 1 - row * 0.035)
                stroke(
                    cr,
                    (
                        ((i / (len(levels) - 1) - 0.5) * (2.6 - row * 0.05), y - 0.42 * val)
                        for i, val in enumerate(levels)
                    ),
                )
    elif style == "Scope":
        cr.set_line_width(0.025)
        stroke(
            cr, ((i * 2.6 / len(wave) - 1.3, -0.8 * math.tanh(val * 4)) for i, val in enumerate(wave))
        )
    elif style == "Meters":
        for i, level in enumerate(np.array_split(v, 3)):
            x = (i - 1) * 0.92
            cr.set_source_rgb(*p[i])
            cr.set_line_width(0.065)
            cr.arc(x, 0.15, 0.4, pi, tau)
            cr.stroke()
            a = pi * (1 + np.mean(level))
            cr.set_line_width(0.024)
            stroke(cr, [(x, 0.15), (x + 0.36 * cos(a), 0.15 + 0.36 * sin(a))])
    elif style == "Hex pulse":
        for i in range(-5, 6):
            for j in range(-3, 4):
                x, y = i * 0.23, j * 0.262 + (i % 2) * 0.131
                val = v[int(math.hypot(x, y) * 30) % len(v)]
                r = 0.06 + 0.08 * val
                cr.set_source_rgba(*p[(i + j) % 3], 0.22 + 0.78 * val)
                stroke(cr, ((x + r * cos(k * pi / 3), y + r * sin(k * pi / 3)) for k in range(7)))
    elif style == "Glitch box":
        for i, val in enumerate(v):
            y = (i / len(v) - 0.5) * 1.5
            cr.set_source_rgba(*p[i % 3], 0.3 + val * 0.7)
            cr.rectangle(-0.68 + val * 0.48 * sin(i * 8 + int(t * 14)), y, 1.36, 1.28 / len(v))
            cr.fill()
    elif style == "Cymatics":
        for j in range(4):
            cr.set_source_rgba(*p[j % 3], 0.7)
            stroke(
                cr,
                (
                    (0.86 * sin(u * (3 + j) + t * 0.5), 0.85 * sin(u * 5 + b * 2 + j * 0.2))
                    for u in np.linspace(0, tau, 220)
                ),
            )
    else:
        points = []
        for i in range(135):
            a = i * 2.39996
            r = (i * 0.618 + t * 0.25) % 1
            if style == "Starfield warp":
                r = r * r * 1.6
                x, y = r * cos(a), r * sin(a)
                cr.set_source_rgba(*p[i % 3], min(1, r))
                stroke(cr, [(x, y), (x * (1.1 + b * 0.3), y * (1.1 + b * 0.3))])
                continue
            if style == "Particles":
                r = 0.18 + r * (0.42 + 0.45 * v[i % len(v)])
                x, y = r * cos(a + t * 0.3), r * sin(a + t * 0.3)
            else:
                x, y = 1.2 * sin(a + t * 0.17), 0.8 * cos(i * 12.23 + t * 0.23)
                for px, py in points[-35:]:
                    if (px - x) ** 2 + (py - y) ** 2 < 0.064:
                        cr.set_source_rgba(*p[0], 0.18 + b * 0.5)
                        stroke(cr, [(x, y), (px, py)])
                points.append((x, y))
            cr.set_source_rgb(*p[i % 3])
            disc(cr, x, y, 0.01 + 0.032 * v[i % len(v)])
    cr.restore()


def edge(win, cr, w, h, p):
    app = win.app
    name = (
        "Spectrum"
        if win.kind == "bottom" and app.settings["panel_spectrum"]
        else app.settings["edge_style"]
    )
    t = time.monotonic()
    b = app.scene_bass
    if win.kind in ("left", "right"):
        cr.transform(cairo.Matrix(0, 1, 1, 0, 0, 0))
        w, h = h, w
    if win.kind in ("bottom", "right"):
        cr.translate(0, h)
        cr.scale(1, -1)
    import colorsys

    values = app.audio.levels
    for i in range(96):
        u = i / 96
        level = min(1, float(values[int(u * 63)]) ** 0.5 * 4)
        phase = (u - t * 0.25) % 1
        height = {
            "Glow": 0.8,
            "Spectrum": level,
            "Pulse": b,
            "Comet": phase**5,
            "Prism": 0.7,
            "Dashes": 0.8 if i % 4 else 0,
            "Dots": 0.6,
            "Flare": abs(sin(pi * u)) ** 8,
            "Ribbon": 0.5 + 0.45 * sin(u * 20 - t * 4),
            "Steps": round(level * 5) / 5,
            "Twin": abs(cos(u * tau - t)) ** 6,
            "Sweep": phase,
            "Echo": abs(sin(u * 15 + t * 3)),
            "Ice": 0.25 + 0.75 * level,
            "Embers": level**2,
            "Rainbow": 0.85,
        }[name]
        colour = p[0]
        if name == "Ice":
            colour = (0.4, 0.85, 1)
        if name == "Embers":
            colour = (1, 0.25, 0.08)
        if name == "Rainbow":
            colour = colorsys.hsv_to_rgb(phase, 0.72, 1)
        if name == "Prism":
            colour = p[i // 32]
        if name == "Dots":
            cr.set_source_rgba(*colour, 0.45 + 0.5 * b)
            disc(cr, u * w, 4, 2 + 2 * b)
        elif height > 0:
            field = cairo.LinearGradient(0, 0, 0, max(1, h * height))
            field.add_color_stop_rgba(0, *colour, 0.44 + 0.54 * b)
            field.add_color_stop_rgba(1, *colour, 0)
            cr.set_source(field)
            cr.rectangle(w * u, 0, w / 96 + 0.5, h)
            cr.fill()


def split_foreground(image):
    """Trace a continuous high-contrast horizon across a downsampled picture."""
    sample = image.scale_simple(256, 144, GdkPixbuf.InterpType.BILINEAR)
    rgb = np.frombuffer(sample.get_pixels(), np.uint8).reshape(144, 256, -1)[:, :, :3].astype(float)
    contrast = np.linalg.norm(rgb[1:] - rgb[:-1], axis=2)
    score = contrast - 0.6 * np.abs(np.arange(143)[:, None] - 81)
    score[:30] = -1000
    score[125:] = -1000
    parent = np.zeros_like(score, dtype=int)
    for x in range(1, 256):
        prev = np.pad(score[:, x - 1], 2, constant_values=-np.inf)
        costs = np.stack([prev[i : i + 143] - abs(i - 2) * 6 for i in range(5)])
        parent[:, x] = np.argmax(costs, axis=0) - 2
        score[:, x] += costs.max(axis=0)
    seam = np.zeros(256)
    y = int(score[:, -1].argmax())
    for x in range(255, -1, -1):
        seam[x] = y
        y += parent[y, x]
    width, height = image.get_width(), image.get_height()
    line = np.interp(np.arange(width) * 256 / width, np.arange(256), seam) * height / 144
    rgba = image.add_alpha(False, 0, 0, 0)
    data = np.frombuffer(rgba.get_pixels(), np.uint8).reshape(height, width, 4).copy()
    for start in range(0, height, 64):
        rows = np.arange(start, min(start + 64, height))[:, None]
        alpha = np.clip((rows - line) / max(4, height * 0.018) + 0.5, 0, 1)
        data[start : start + 64, :, 3] = (data[start : start + 64, :, 3] * alpha).astype(np.uint8)
    return GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(data.tobytes()), GdkPixbuf.Colorspace.RGB, True, 8, width, height, width * 4
    )


def wallpaper(win, cr, w, h, p, t, b):
    app = win.app
    mode = app.settings["wall"]
    studio = app.studio
    image = studio.photo if mode == "Living wallpaper" else app.cover_background
    if mode == "Environments":
        cr.set_source_rgb(0.025, 0.027, 0.063)
        cr.paint()
        halo(cr, w * 0.5, h * 0.5, h * 0.85, p[1], 0.25 + b * 0.45)
        for i in range(90):
            x = (i * 0.618033 + t * 0.006) % 1 * w
            y = (i * 0.373 + t * (0.4 if b > 0.45 else 0.035)) % 1 * h
            cr.set_source_rgba(*p[i % 3], 0.38)
            if b > 0.45:
                stroke(cr, [(x, y), (x - 7, y + 28)])
            elif app.audio.levels[32:].mean() > 0.001:
                stroke(cr, [(x, y), (x + 34, y + 65), (x - 34, y + 65), (x, y)])
            else:
                halo(cr, x, y, 10 + i % 20, p[i % 3], 0.28)
    elif mode != "Off" and image:
        for layer in range(2 if mode == "Living wallpaper" and studio.foreground else 1):
            if layer:
                image = studio.foreground
            cr.save()
            scale = max(w / image.get_width(), h / image.get_height()) * (1.08 + layer * 0.045 * b)
            cr.translate(
                (w - image.get_width() * scale) / 2 + 0.03 * w * sin(t * 0.09),
                (h - image.get_height() * scale) / 2,
            )
            cr.scale(scale, scale)
            Gdk.cairo_set_source_pixbuf(cr, image, 0, 0)
            cr.paint()
            cr.restore()
        halo(cr, w * 0.55, h * 0.17, h * 0.7, p[0], 0.42 * b)
    if app.settings["span"]:
        rect = win.monitor.get_geometry()
        cr.set_line_width(3)
        for j in range(5):
            cr.set_source_rgba(*p[j % 3], 0.8 - j * 0.12)
            stroke(
                cr,
                (
                    (x, h * 0.5 + h * (0.07 + 0.22 * b) * sin((x + rect.x) * 0.006 - t * 3 + j * 0.24))
                    for x in range(0, w + 6, 5)
                ),
            )


def cursor(win, cr, p, t, b):
    rect = win.monitor.get_geometry()
    _, x, y = win.get_display().get_default_seat().get_pointer().get_position()
    point = (x - rect.x, y - rect.y)
    if not hasattr(win, "trail"):
        win.trail = deque(maxlen=24)
        win.last_point = None
    if point != win.last_point:
        win.trail.append((t, *point))
        win.last_point = point
    while win.trail and t - win.trail[0][0] > 0.55:
        win.trail.popleft()
    mode = win.app.settings["pointer"]
    for i, (start, x, y) in enumerate(win.trail):
        age = (t - start) / 0.55
        cr.set_source_rgba(*p[i % 3], 1 - age)
        if mode == "Ribbon" and i:
            cr.set_line_width((1 - age) * (5 + b * 10))
            stroke(cr, [win.trail[i - 1][1:], (x, y)])
        if mode == "Rings":
            cr.set_line_width(2)
            cr.arc(x, y, age * 30 + 6 * b, 0, tau)
            cr.stroke()
        if mode == "Sparks":
            for j in range(4):
                a = i + j * 1.57
                disc(cr, x + 28 * age * cos(a), y + 28 * age * sin(a), 2 + 2 * b)


def card(win, cr, w, h, p, t, b):
    from scene_windows import rounded
    from datetime import date
    import calendar

    app = win.app
    studio = app.studio
    kind = win.kind
    media = app.current_media()

    def label(text, y, size=15, colour=(1, 1, 1), x=15, width=None):
        win.label(cr, text, x, y, width or w - x - 12, size, (*colour, 1), True)

    if kind == "Waves":
        for j in range(10):
            cr.set_source_rgba(*p[j % 3], 0.65)
            cr.set_line_width(1 + j * 0.14)
            stroke(
                cr,
                (
                    (
                        i,
                        h * 0.5
                        + sin(i * 0.023 + t * 2 + j * 0.25) * sin(pi * i / w) * h * (0.12 + b * 0.34),
                    )
                    for i in range(0, w, 3)
                ),
            )
        return
    if kind == "Murmuration":
        cr.set_line_width(1.5)
        for i in range(170):
            x = w * (0.5 + 0.34 * sin(i * 2.39 + t * 0.42) + 0.11 * sin(t * 0.71))
            y = h * (0.5 + 0.19 * cos(i * 24 + t * 0.42) + 0.26 * sin(x * 0.02 + t))
            r = 2 + b * 3
            cr.set_source_rgba(*p[i % 3], 0.8)
            stroke(cr, [(x - r, y + r * sin(i + t * 14)), (x, y), (x + r, y + r * sin(i + t * 14))])
        return
    if kind in ("Track", "Neon"):
        if kind == "Neon":
            halo(cr, w / 2, h / 2, w / 2, p[1], 0.4 + 0.5 * b)
            rounded(cr, 8, 8, w - 16, h - 16, 15)
            cr.set_source_rgb(*p[0])
            cr.set_line_width(2 + b * 3)
            cr.stroke()
        label(media.title, 36, 23, p[0])
        label(media.artist, 74, 14, p[2])
        return
    rounded(cr, 1, 1, w - 2, h - 2, 18)
    cr.clip()
    if app.settings["glass"] or kind == "Cassette":
        cr.set_source_rgba(0.06, 0.055, 0.095, 0.8)
        cr.paint()
        rounded(cr, 1, 1, w - 2, h - 2, 18)
        cr.set_source_rgba(*p[0], 0.45)
        cr.stroke()
    if kind == "Fluid":
        _, px, py = win.get_display().get_default_seat().get_pointer().get_position()
        rect = win.monitor.get_geometry()
        px -= rect.x + win.x
        py -= rect.y + win.y
        mode = app.settings["fluid"]
        for i in range(0 if mode == "Liquid" else 90):
            x = (i * 0.618 + t * 0.035) % 1 * w
            y = h * (0.55 + 0.24 * sin(i * 31.7 + t) + b * 0.15 * cos(x * 0.1))
            push = 35 * math.exp(-((x - px) ** 2 + (y - py) ** 2) / 3600)
            if mode == "Smoke":
                halo(cr, x, y - push, 30 + b * 25, p[i % 3], 0.18)
            elif mode == "Particles":
                cr.set_source_rgb(*p[i % 3])
                disc(cr, x, y - push, 2 + 3 * b)
        if mode == "Liquid":
            for j in range(3):
                cr.set_source_rgba(*p[j], 0.64)
                cr.move_to(0, h)
                for x in range(w):
                    cr.line_to(
                        x,
                        h * (0.42 + 0.1 * j)
                        + sin(x * 0.032 + t * 3 + j) * (6 + 16 * b)
                        - 35 * math.exp(-((x - px) ** 2 + (py - h / 2) ** 2) / 2000),
                    )
                cr.line_to(w, h)
                cr.fill()
    elif kind in ("Cassette", "CD"):
        if kind == "Cassette":
            cr.set_source_rgb(*p[2])
            cr.rectangle(14, 48, w - 28, 66)
            cr.fill()
        for x in ((84, w - 84) if kind == "Cassette" else (w / 2,)):
            r = 27 if kind == "Cassette" else 43
            cr.set_source_rgb(*p[0])
            disc(cr, x, 81, r)
            for i in range(8):
                a = i * pi / 4 + (t * 2 if media.playing or app.demo else 0)
                cr.set_source_rgb(0.06, 0.06, 0.12)
                disc(cr, x + cos(a) * r * 0.65, 81 + sin(a) * r * 0.65, r * 0.11)
            disc(cr, x, 81, r * 0.22)
        label(media.title, 10)
        label(media.artist, 126, 12, p[0])
    elif kind == "System":
        for i, (name, series) in enumerate(studio.metrics.series.items()):
            x = 12 + i * 76
            label(name, 14, 12, p[0], x)
            label(studio.metrics.labels.get(name, "—"), 115, 10, (1, 1, 1), x)
            if not series:
                continue
            cr.set_source_rgb(*p[i % 3])
            cr.set_line_width(4)
            mode = app.settings["system_view"]
            if mode == "Rings":
                cr.arc(x + 26, 74, 22, -pi / 2, -pi / 2 + tau * series[-1])
                cr.stroke()
            elif mode == "Graphs":
                stroke(cr, ((x + j, 100 - 52 * y) for j, y in enumerate(series)))
            else:
                cr.rectangle(x, 100, 44, -60 * series[-1])
                cr.fill()
    elif kind == "Calendar":
        today = date.today()
        label(today.strftime("%B %Y"), 8, 15, p[0])
        for j, week in enumerate(calendar.monthcalendar(today.year, today.month)):
            for i, day in enumerate(week):
                if day:
                    label(
                        str(day), 33 + 18 * j, 12, p[1] if day == today.day else (1, 1, 1), 16 + 42 * i
                    )
    elif kind == "Disk":
        usage = studio.disk
        label("/  ·  Disk", 24, 15, p[0])
        label(f"{usage.free/1e9:.1f} GB / {usage.total/1e9:.1f} GB", 60, 19)
        cr.set_source_rgb(*p[1])
        cr.rectangle(15, 107, (w - 30) * usage.used / usage.total, 7)
        cr.fill()
    elif kind == "Stats":
        label("Listening time", 18, 15, p[0])
        label(f"{studio.stats['seconds']//60} min   ·   {studio.stats['tracks']} tracks", 60, 20)
        label(media.artist, 104, 13, p[2])
    elif kind == "Weather":
        label("Open-Meteo", 15, 14, p[0])
        for i, line in enumerate(studio.forecast.splitlines()):
            label(line, 53 + i * 33, 16)


def draw_scene(win, cr, w, h, p):
    t = time.monotonic()
    b = win.app.scene_bass
    if win.kind == "wall":
        wallpaper(win, cr, w, h, p, t, b)
    elif win.kind == "pointer":
        cursor(win, cr, p, t, b)
    else:
        card(win, cr, w, h, p, t, b)
