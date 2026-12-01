#!/usr/bin/env python3
"""
Dashboard meteo per Kindle Paperwhite 2 (758x1024, scala di grigi).

Uso:
  python weather_server.py              avvia il server su http://0.0.0.0:8000/kindle.png
  python weather_server.py --once x.png salva un'immagine e termina
  python weather_server.py --demo       usa dati finti (senza internet)

Serve solo Pillow:  pip install pillow
Dati meteo: Open-Meteo (gratuito, nessuna chiave API).
"""
import argparse
import io
import json
import math
import os
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

# ---------------- CONFIGURAZIONE ----------------
# I valori reali si impostano con variabili d'ambiente (su GitHub: "secrets"), così il codice
# pubblico non contiene le coordinate di casa. Senza variabili si usano quelle generiche sotto.
LOCATION_NAME = os.environ.get("KINDLE_PLACE") or "Asolo"
LAT = float(os.environ.get("KINDLE_LAT") or 45.80)
LON = float(os.environ.get("KINDLE_LON") or 11.91)
ELEVATION = float(os.environ.get("KINDLE_ELEVATION") or 90)   # metri s.l.m.
TIMEZONE = "Europe/Rome"
PORT = 8000
CACHE_SECONDS = 600          # ogni quanto si scaricano nuovi dati
W, H = 758, 1024             # risoluzione del Paperwhite 2
MARGIN = 28
# ------------------------------------------------

DAYS_IT = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]
DAYS_LONG = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MONTHS_IT = ["gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"]

FONTS_REG = ["DejaVuSans.ttf", "arial.ttf", "Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
             "/System/Library/Fonts/Supplemental/Arial.ttf"]
FONTS_BOLD = ["DejaVuSans-Bold.ttf", "arialbd.ttf", "Arial Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/System/Library/Fonts/Supplemental/Arial Bold.ttf"]


def font(size, bold=False):
    for name in (FONTS_BOLD if bold else FONTS_REG):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


# ---------------- DATI ----------------
def describe(code):
    """Codice WMO -> (descrizione italiana, tipo di icona)."""
    if code == 0:
        return "Sereno", "sun"
    if code in (1, 2):
        return "Poco nuvoloso", "partly"
    if code == 3:
        return "Coperto", "cloud"
    if code in (45, 48):
        return "Nebbia", "fog"
    if code in (51, 53, 55, 56, 57):
        return "Pioviggine", "rain"
    if code in (61, 63, 65, 66, 67, 80, 81, 82):
        return "Pioggia", "rain"
    if code in (71, 73, 75, 77, 85, 86):
        return "Neve", "snow"
    if code in (95, 96, 99):
        return "Temporale", "storm"
    return "Variabile", "cloud"


def fetch_weather():
    params = urlencode({
        "latitude": LAT, "longitude": LON, "elevation": ELEVATION, "timezone": TIMEZONE,
        "forecast_days": 6,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "hourly": "temperature_2m,precipitation_probability",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    url = "https://api.open-meteo.com/v1/forecast?" + params
    last = None
    for attempt in range(1, 6):
        try:
            req = Request(url, headers={"User-Agent": "kindle-meteo/1.0"})
            with urlopen(req, timeout=20) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"tentativo {attempt}/5 fallito: {e}", flush=True)
            if attempt < 5:
                time.sleep(10 * attempt)   # pause crescenti: 10, 20, 30, 40 s
    raise last


def demo_weather():
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    hours, temps, prob = [], [], []
    for i in range(6 * 24):
        t = now.replace(hour=0) + (datetime(2000, 1, 1, 1) - datetime(2000, 1, 1)) * i
        hours.append(t.strftime("%Y-%m-%dT%H:00"))
        temps.append(round(8 + 5 * math.sin((t.hour - 9) / 24 * 2 * math.pi), 1))
        prob.append(max(0, int(60 * math.sin(i / 7))))
    days = [(now.replace(hour=0) + (datetime(2000, 1, 2) - datetime(2000, 1, 1)) * i).strftime("%Y-%m-%d")
            for i in range(6)]
    return {
        "current": {"time": now.strftime("%Y-%m-%dT%H:%M"), "temperature_2m": 11.4,
                    "apparent_temperature": 9.8, "relative_humidity_2m": 78,
                    "weather_code": 2, "wind_speed_10m": 9.3},
        "hourly": {"time": hours, "temperature_2m": temps, "precipitation_probability": prob},
        "daily": {"time": days, "weather_code": [2, 61, 3, 0, 95, 71],
                  "temperature_2m_max": [13, 11, 10, 14, 12, 2],
                  "temperature_2m_min": [6, 7, 5, 4, 8, -2],
                  "precipitation_probability_max": [10, 80, 30, 0, 70, 50]},
    }


# ---------------- ICONE ----------------
def _cloud(d, cx, cy, s, fill=255):
    w = max(3, int(s * 0.045))
    parts = [("c", cx - 0.20 * s, cy + 0.04 * s, 0.16 * s),
             ("c", cx - 0.02 * s, cy - 0.08 * s, 0.22 * s),
             ("c", cx + 0.20 * s, cy + 0.03 * s, 0.17 * s),
             ("r", cx - 0.36 * s, cy + 0.04 * s, cx + 0.37 * s, cy + 0.21 * s)]
    for grow, color in ((w, 0), (0, fill)):
        for p in parts:
            if p[0] == "c":
                _, x, y, r = p
                d.ellipse([x - r - grow, y - r - grow, x + r + grow, y + r + grow], fill=color)
            else:
                _, x0, y0, x1, y1 = p
                d.rounded_rectangle([x0 - grow, y0 - grow, x1 + grow, y1 + grow],
                                    radius=0.085 * s + grow, fill=color)


def _sun(d, cx, cy, s):
    w = max(3, int(s * 0.05))
    r = s * 0.20
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=0, width=w)
    for i in range(8):
        a = i * math.pi / 4
        d.line([cx + math.cos(a) * s * 0.30, cy + math.sin(a) * s * 0.30,
                cx + math.cos(a) * s * 0.44, cy + math.sin(a) * s * 0.44], fill=0, width=w)


def icon(d, kind, cx, cy, s):
    w = max(3, int(s * 0.05))
    if kind == "sun":
        _sun(d, cx, cy, s)
    elif kind == "partly":
        _sun(d, cx - s * 0.12, cy - s * 0.14, s * 0.8)
        _cloud(d, cx + s * 0.08, cy + s * 0.12, s * 0.85)
    elif kind == "cloud":
        _cloud(d, cx, cy, s)
    elif kind == "rain":
        _cloud(d, cx, cy - s * 0.10, s)
        for dx in (-0.22, 0.0, 0.22):
            x = cx + dx * s
            d.line([x + 0.04 * s, cy + 0.20 * s, x - 0.04 * s, cy + 0.38 * s], fill=0, width=w)
    elif kind == "snow":
        _cloud(d, cx, cy - s * 0.10, s)
        for dx in (-0.22, 0.0, 0.22):
            x, y, r = cx + dx * s, cy + 0.30 * s, 0.035 * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=0)
    elif kind == "storm":
        _cloud(d, cx, cy - s * 0.10, s)
        d.polygon([(cx + 0.05 * s, cy + 0.14 * s), (cx - 0.10 * s, cy + 0.32 * s),
                   (cx + 0.0 * s, cy + 0.32 * s), (cx - 0.07 * s, cy + 0.46 * s),
                   (cx + 0.13 * s, cy + 0.26 * s), (cx + 0.03 * s, cy + 0.26 * s)], fill=0)
    elif kind == "fog":
        for i, dy in enumerate((-0.18, -0.03, 0.12, 0.27)):
            off = 0.06 * s if i % 2 else -0.06 * s
            d.line([cx - 0.36 * s + off, cy + dy * s, cx + 0.36 * s + off, cy + dy * s], fill=0, width=w)


# ---------------- DISEGNO ----------------
def render(data):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    cur, hourly, daily = data["current"], data["hourly"], data["daily"]
    now = datetime.fromisoformat(cur["time"])

    # Intestazione
    d.text((MARGIN, 24), LOCATION_NAME, font=font(46, True), fill=0)
    date_txt = f"{DAYS_LONG[now.weekday()]} {now.day} {MONTHS_IT[now.month - 1]}"
    d.text((W - MARGIN, 40), date_txt, font=font(30), fill=0, anchor="ra")
    d.line([MARGIN, 92, W - MARGIN, 92], fill=0, width=4)

    # Condizioni attuali
    desc, kind = describe(cur["weather_code"])
    icon(d, kind, 180, 250, 250)
    d.text((W - MARGIN, 112), f"{round(cur['temperature_2m'])}°", font=font(150, True), fill=0, anchor="ra")
    d.text((W - MARGIN, 262), desc, font=font(40, True), fill=0, anchor="ra")
    d.text((W - MARGIN, 318), f"Percepita {round(cur['apparent_temperature'])}°", font=font(30), fill=0, anchor="ra")

    # Riga dettagli
    today_prob = daily["precipitation_probability_max"][0]
    cells = [("Umidità", f"{round(cur['relative_humidity_2m'])}%"),
             ("Vento", f"{round(cur['wind_speed_10m'])} km/h"),
             ("Pioggia", f"{today_prob}%")]
    d.line([MARGIN, 395, W - MARGIN, 395], fill=0, width=2)
    cw = (W - 2 * MARGIN) / len(cells)
    for i, (label, value) in enumerate(cells):
        x = MARGIN + cw * (i + 0.5)
        d.text((x, 415), label, font=font(24), fill=0, anchor="ma")
        d.text((x, 445), value, font=font(36, True), fill=0, anchor="ma")
    d.line([MARGIN, 505, W - MARGIN, 505], fill=0, width=2)

    # Grafico prossime 24 ore
    times = [datetime.fromisoformat(t) for t in hourly["time"]]
    start = next((i for i, t in enumerate(times) if t >= now.replace(minute=0, second=0, microsecond=0)), 0)
    temps = hourly["temperature_2m"][start:start + 25]
    probs = hourly["precipitation_probability"][start:start + 25]
    tt = times[start:start + 25]
    gx0, gx1, gy0, gy1 = MARGIN + 20, W - MARGIN - 14, 590, 668
    d.text((MARGIN, 515), "Prossime 24 ore", font=font(26, True), fill=0)
    tmin, tmax = min(temps), max(temps)
    span = max(tmax - tmin, 4)
    n = len(temps)

    def px(i):
        return gx0 + (gx1 - gx0) * i / (n - 1)

    def py(v):
        return gy1 - (gy1 - gy0) * (v - tmin) / span

    bar_w = (gx1 - gx0) / n * 0.7
    for i, p in enumerate(probs):          # barre di probabilità di pioggia (grigio)
        if p:
            h = (gy1 - gy0) * 0.45 * p / 100
            d.rectangle([px(i) - bar_w / 2, gy1 - h + 28, px(i) + bar_w / 2, gy1 + 28], fill=190)
    pts = [(px(i), py(v)) for i, v in enumerate(temps)]
    d.line(pts, fill=0, width=4, joint="curve")
    for i in range(0, n, 3):
        d.ellipse([pts[i][0] - 4, pts[i][1] - 4, pts[i][0] + 4, pts[i][1] + 4], fill=0)
        d.text((px(i), gy1 + 34), f"{tt[i].hour:02d}", font=font(22), fill=0, anchor="ma")
    imax, imin = temps.index(tmax), temps.index(tmin)
    d.text((pts[imax][0], pts[imax][1] - 10), f"{round(tmax)}°", font=font(24, True), fill=0, anchor="ms")
    d.text((pts[imin][0], pts[imin][1] + 8), f"{round(tmin)}°", font=font(24, True), fill=0, anchor="ma")
    d.line([MARGIN, 745, W - MARGIN, 745], fill=0, width=2)

    # Previsioni 5 giorni
    row_h = 44
    for r in range(5):
        i = r + 1 if r + 1 < len(daily["time"]) else r
        day = datetime.fromisoformat(daily["time"][i])
        y = 754 + r * row_h
        label = DAYS_LONG[day.weekday()].capitalize()
        d.text((MARGIN, y + row_h / 2), label, font=font(28, True), fill=0, anchor="lm")
        icon(d, describe(daily["weather_code"][i])[1], 350, y + row_h / 2, 44)
        p = daily["precipitation_probability_max"][i]
        d.text((440, y + row_h / 2), f"{p}%", font=font(24), fill=0, anchor="lm")
        d.text((W - MARGIN - 90, y + row_h / 2), f"{round(daily['temperature_2m_min'][i])}°",
               font=font(28), fill=0, anchor="rm")
        d.text((W - MARGIN, y + row_h / 2), f"{round(daily['temperature_2m_max'][i])}°",
               font=font(30, True), fill=0, anchor="rm")

    # Piè di pagina
    d.line([MARGIN, 978, W - MARGIN, 978], fill=0, width=2)
    # La riga 41 della griglia di eips (y 984-1008) ospita la batteria scritta dal Kindle: stessa fascia
    d.text((MARGIN, 993), f"Aggiornato alle {now:%H:%M}", font=font(18), fill=0, anchor="lm")
    return img


def error_image(msg):
    img = Image.new("L", (W, H), 255)
    d = ImageDraw.Draw(img)
    d.text((W // 2, H // 2 - 30), "Dati non disponibili", font=font(44, True), fill=0, anchor="mm")
    d.text((W // 2, H // 2 + 30), msg[:50], font=font(24), fill=0, anchor="mm")
    d.text((W // 2, H // 2 + 80), datetime.now().strftime("%H:%M"), font=font(30), fill=0, anchor="mm")
    return img


def to_png(img):
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


# ---------------- SERVER ----------------
class Cache:
    def __init__(self, demo):
        self.demo, self.png, self.ts, self.lock = demo, None, 0, threading.Lock()

    def get(self):
        with self.lock:
            if self.png is None or time.time() - self.ts > CACHE_SECONDS:
                try:
                    data = demo_weather() if self.demo else fetch_weather()
                    self.png = to_png(render(data))
                    self.ts = time.time()
                    print(time.strftime("%H:%M:%S"), "immagine aggiornata", flush=True)
                except Exception as e:  # noqa: BLE001
                    print(time.strftime("%H:%M:%S"), "errore:", e, flush=True)
                    if self.png is None:
                        return to_png(error_image(str(e)))
            return self.png


def make_handler(cache):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/kindle.png":
                body = cache.get()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            else:
                body = b"Apri /kindle.png"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def log_message(self, fmt, *args):
            print(time.strftime("%H:%M:%S"), self.client_address[0], fmt % args, flush=True)

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", metavar="FILE", help="salva un PNG e termina")
    ap.add_argument("--demo", action="store_true", help="dati finti, senza internet")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()

    cache = Cache(args.demo)
    if args.once:
        # In modalità --once un errore interrompe il programma (nessuna immagine "di errore"
        # da pubblicare): su GitHub resta così online l'ultima immagine buona.
        data = demo_weather() if args.demo else fetch_weather()
        with open(args.once, "wb") as f:
            f.write(to_png(render(data)))
        print("salvato", args.once)
        return
    print(f"Server su http://0.0.0.0:{args.port}/kindle.png  (Ctrl+C per fermare)")
    ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(cache)).serve_forever()


if __name__ == "__main__":
    main()
