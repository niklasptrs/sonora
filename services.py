"""Local data providers and optional online queries."""

from collections import deque
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from lyrics import Lyrics, LyricLine, load_lyrics, LyricsError
from desktop_settings import atomic_write


def lyric_path(root, track):
    name = hashlib.sha256(json.dumps(track).encode()).hexdigest()
    return root / "lyrics-cache" / (name + ".json")


def cache_lyrics(root, track, data):
    lines = [(l.time_ms, l.text, l.cues, l.start_ms) for l in data.lines]
    atomic_write(lyric_path(root, track), json.dumps([data.plain, lines, data.instrumental]).encode())


def offline(root, track, folder):
    title, artist = track
    if folder:
        for name in (artist + " - " + title, title):
            if not name or "/" in name or "\0" in name:
                continue
            for ext in (".lrc", ".txt"):
                path = Path(folder) / (name + ext)
                try:
                    if path.is_file() and not path.is_symlink():
                        return load_lyrics(path)
                except (OSError, LyricsError):
                    pass
    try:
        plain, lines, instrumental = json.loads(lyric_path(root, track).read_text())
        return Lyrics(
            plain,
            tuple(
                LyricLine(ms, text, tuple(map(tuple, cues)), start) for ms, text, cues, start in lines
            ),
            "cache",
            instrumental,
        )
    except (OSError, ValueError, TypeError):
        return None


def query(url, **params):
    with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(params), timeout=7) as reply:
        return json.loads(reply.read(500000))


def cover_url(title, artist):
    term = artist + " " + title
    try:
        results = query("https://itunes.apple.com/search", term=term, entity="song", limit=1)
        if results.get("results"):
            url = results["results"][0].get("artworkUrl100", "")
            if url.startswith("https://"):
                return url.replace("100x100bb", "600x600bb")
    except (OSError, ValueError):
        pass
    results = query("https://api.deezer.com/search", q=term, limit=1)
    if results.get("data"):
        url = results["data"][0].get("album", {}).get("cover_big", "")
        if url.startswith("https://"):
            return url
    return ""


def weather(city):
    result = query("https://geocoding-api.open-meteo.com/v1/search", name=city, count=1)
    if not result.get("results"):
        return "Ort nicht gefunden"
    place = result["results"][0]
    data = query(
        "https://api.open-meteo.com/v1/forecast",
        latitude=place["latitude"],
        longitude=place["longitude"],
        current="temperature_2m,wind_speed_10m,precipitation",
    )["current"]
    return f"{place['name']}  ·  {data['temperature_2m']} °C\n{data['wind_speed_10m']} km/h   ·   {data['precipitation']} mm"


def command(*args):
    return subprocess.check_output(args, timeout=3, text=True, stderr=subprocess.DEVNULL).strip()


def streams():
    sinks = {s["index"]: s["name"] for s in json.loads(command("pactl", "-f", "json", "list", "sinks"))}
    for item in json.loads(command("pactl", "-f", "json", "list", "sink-inputs")):
        props = item["properties"]
        name = props.get("application.process.binary") or props.get("application.name")
        if name and item["sink"] in sinks:
            yield name, str(item["index"]), sinks[item["sink"]] + ".monitor"


def available_sources():
    items = {"": "Standardausgabe"}
    for name, index, monitor in streams():
        items["app:" + name] = "App · " + name
    for line in command("pactl", "list", "short", "sources").splitlines():
        name = line.split("\t")[1]
        items[name] = name
    return items


def resolve(source):
    if source.startswith("app:"):
        for name, index, monitor in streams():
            if name == source[4:]:
                return monitor, index
        return None, None
    if source:
        return source, None
    sink = command("pactl", "get-default-sink")
    return (sink + ".monitor" if sink else None), None


def update_info():
    candidate = command("apt-cache", "policy", "sonora")
    versions = [
        row.strip().split()[0]
        for row in candidate.splitlines()
        if row.strip() and row.strip()[0].isdigit()
    ]
    versions = [
        v
        for v in versions
        if "." in v and subprocess.run(["dpkg", "--compare-versions", v, "gt", "0.9.0"]).returncode == 0
    ]
    if not versions:
        return "Sonora 0.9.0 · Kein neueres APT-Paket gefunden", False
    return command("apt-cache", "show", "sonora=" + versions[0])[:1200], True


class Metrics:
    def __init__(self):
        self.previous = None
        self.series = {k: deque(maxlen=50) for k in ("CPU", "GPU", "RAM", "Net")}
        self.labels = {}

    def sample(self):
        cpu = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        mem = {
            line.split(":")[0]: int(line.split()[1])
            for line in Path("/proc/meminfo").read_text().splitlines()
        }
        net = sum(
            int(row.split()[1]) + int(row.split()[9])
            for row in Path("/proc/net/dev").read_text().splitlines()[2:]
        )
        now = time.monotonic()
        total = sum(cpu)
        last, idle, traffic, stamp = self.previous or (total, cpu[3], net, now)
        self.previous = total, cpu[3], net, now
        speed = max(0, net - traffic) / max(0.01, now - stamp) / 1e6
        values = {
            "CPU": 1 - (cpu[3] - idle) / max(1, total - last),
            "RAM": 1 - mem["MemAvailable"] / mem["MemTotal"],
            "Net": min(1, speed / 100),
        }
        for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
            try:
                values["GPU"] = int(path.read_text()) / 100
                break
            except (OSError, ValueError):
                continue
        if "GPU" not in values and shutil.which("nvidia-smi"):
            try:
                values["GPU"] = (
                    float(
                        command(
                            "nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"
                        ).splitlines()[0]
                    )
                    / 100
                )
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        for key, series in list(self.series.items()):
            series = series.copy()
            series.append(values.get(key, 0))
            self.series[key] = series
            self.labels[key] = f"{values[key]:.0%}" if key in values else "—"
        self.labels["Net"] = f"{speed:.1f} MB/s"


def cosmic_shortcuts(root, enable):
    """Edit only Sonora's own tagged block in COSMIC's user shortcut map."""
    import re
    import shlex

    path = root.parent / "cosmic/com.system76.CosmicSettings.Shortcuts/v1/custom"
    start = "// Sonora shortcuts start"
    end = "// Sonora shortcuts end"
    original = path.read_text() if path.exists() else "{}"
    if not original.strip().startswith("{") or not original.strip().endswith("}"):
        raise ValueError("Unbekanntes COSMIC-Format")
    clean = re.sub(re.escape(start) + ".*?" + re.escape(end) + "\n?", "", original, flags=re.S)
    if enable:
        entries = []
        for key, option in [("m", "--toggle-widget"), ("f", "--fullscreen")]:
            for modifiers, existing in re.findall(
                r'modifiers:\s*\[([^]]*)\]\s*,\s*key:\s*"([^"]+)"', clean
            ):
                if existing.lower() == key and set(modifiers.replace(" ", "").split(",")) == {
                    "Ctrl",
                    "Alt",
                }:
                    raise ValueError("Strg+Alt+" + key.upper() + " ist bereits belegt")
            executable = Path(__file__).resolve().with_name("run.sh")
            command_line = shlex.join([str(executable), option])
            entries.append(
                '(modifiers: [Ctrl, Alt], key: "'
                + key
                + '", description: Some("Sonora '
                + option
                + '")): Spawn('
                + json.dumps(command_line, ensure_ascii=False)
                + "),"
            )
        clean = clean.replace("{", "{\n" + start + "\n" + "\n".join(entries) + "\n" + end + "\n", 1)
    if clean != original:
        if path.exists() and path.read_text() != original:
            raise ValueError("COSMIC-Konfiguration geändert")
        atomic_write(path, clean.encode())
