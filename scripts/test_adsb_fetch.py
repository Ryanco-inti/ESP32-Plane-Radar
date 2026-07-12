#!/usr/bin/env python3
"""
Mimics the ESP32 ADSB fetch loop to surface JSON parse errors and test
whether gzip encoding is the root cause.

Uses curl under the hood so we get raw bytes exactly as the ESP32 would —
Python's urllib silently decompresses gzip, which would mask the issue.

Usage:
  python3 scripts/test_adsb_fetch.py [lat] [lon] [--no-identity] [--once]

Defaults: lat/lon from config.h kDefaultRadarLat/Lon (your saved location).
--no-identity  Omit Accept-Encoding: identity, reproducing pre-fix behavior.
--once         Run one request and exit instead of looping.
"""

import sys
import json
import time
import subprocess
import tempfile
import os

# ── constants mirrored from firmware ────────────────────────────────────────
KM_PER_NM = 1.852
K_DEFAULT_LAT = 44.88197
K_DEFAULT_LON = -93.22178
K_OUTER_KM = 10.0 * (4.0 / 3.0)   # range index 1: 10 km ring, outer = 13.333 km
K_CENTER_X = 120                    # kSize=240, kCenterX=120
K_BEYOND_RING_MARGIN_PX = 2
K_GRID_OUTER_RADIUS = 107
K_FETCH_INTERVAL_MS = 5000
API_BASE = "https://api.adsb.lol/v2/lat/"


def fetch_radius_km():
    screen_r_px = K_CENTER_X - K_BEYOND_RING_MARGIN_PX   # 118
    return K_OUTER_KM * (screen_r_px / K_GRID_OUTER_RADIUS)


def build_url(lat, lon):
    dist_nm = fetch_radius_km() / KM_PER_NM
    return f"{API_BASE}{lat:.6f}/lon/{lon:.6f}/dist/{dist_nm:.1f}"


def is_gzip(data: bytes) -> bool:
    return len(data) >= 2 and data[0] == 0x1F and data[1] == 0x8B


def fetch_once(url: str, send_identity: bool) -> None:
    with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tf:
        body_path = tf.name
    with tempfile.NamedTemporaryFile(delete=False, suffix=".hdr") as tf:
        header_path = tf.name

    try:
        cmd = [
            "curl", "-s",
            "--dump-header", header_path,
            "--output", body_path,
            # Disable curl's own Accept-Encoding so we control it explicitly
            "--compressed" if False else "--no-compressed",
            "-H", "User-Agent: ESP32-PlaneRadar/1.0",
            # Explicitly disable curl's default gzip negotiation
            "-H", "Accept-Encoding:",
        ]
        if send_identity:
            cmd += ["-H", "Accept-Encoding: identity"]
        cmd.append(url)

        result = subprocess.run(cmd, capture_output=True, timeout=15)
        if result.returncode != 0:
            print(f"  curl error: {result.stderr.decode().strip()}")
            return

        with open(header_path, "rb") as f:
            headers_raw = f.read().decode("latin-1", errors="replace")
        with open(body_path, "rb") as f:
            body = f.read()

        # Parse status line and relevant headers
        lines = headers_raw.splitlines()
        status_line = lines[0] if lines else "?"
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()

        http_status = status_line.split(" ")[1] if " " in status_line else "?"
        enc = headers.get("content-encoding", "<none>")
        ct = headers.get("content-type", "?")

        print(f"  HTTP {http_status} | Content-Encoding: {enc} | Content-Type: {ct} | body: {len(body)} bytes")

        if http_status != "200":
            snippet = body[:128].decode("latin-1", errors="replace")
            print(f"  Body: {snippet!r}")
            return

        if is_gzip(body):
            print(f"  GZIP DETECTED — body starts with gzip magic bytes (\\x1f\\x8b)")
            print(f"  This is what the ESP32 would see — ArduinoJson would return InvalidInput")
            print(f"  First 16 bytes: {body[:16].hex()}")
            return

        print(f"  First 16 bytes: {body[:16].hex()}")

        try:
            doc = json.loads(body)
            ac = doc.get("ac", [])
            print(f"  JSON OK: {len(ac)} aircraft")
        except json.JSONDecodeError as e:
            snippet = body[:64].decode("latin-1", errors="replace")
            print(f"  JSON PARSE ERROR: {e}")
            print(f"  First 64 bytes: {snippet!r}")

    finally:
        for p in (body_path, header_path):
            try:
                os.unlink(p)
            except OSError:
                pass


def main():
    args = sys.argv[1:]
    send_identity = "--no-identity" not in args
    run_once = "--once" in args
    args = [a for a in args if not a.startswith("--")]

    lat = float(args[0]) if len(args) > 0 else K_DEFAULT_LAT
    lon = float(args[1]) if len(args) > 1 else K_DEFAULT_LON

    url = build_url(lat, lon)
    interval_s = K_FETCH_INTERVAL_MS / 1000.0

    mode = "WITH Accept-Encoding: identity (post-fix)" if send_identity else "WITHOUT Accept-Encoding (pre-fix)"
    print(f"ADSB fetch test — {mode}")
    print(f"URL: {url}")
    if not run_once:
        print(f"Polling every {interval_s:.1f}s — Ctrl+C to stop")
    print()

    iteration = 0
    while True:
        iteration += 1
        print(f"[{iteration}] {time.strftime('%H:%M:%S')}")
        fetch_once(url, send_identity)
        if run_once:
            break
        time.sleep(interval_s)


if __name__ == "__main__":
    main()
