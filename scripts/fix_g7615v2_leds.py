#!/usr/bin/env python3
"""
Fix ZTE ZXHN G7615V2 front-panel LEDs for the China Telecom BOM (upstream issue #414).

DTS nodes and GPIO mapping after fix (all GPIO_ACTIVE_LOW, 0=on, 1=off):

  node        physical lamp   old DTS GPIO   new GPIO
  ----------  -------------  -------------  ------------
  led_power   电源           gpio1.13       gpio1.6
  led-wlan    无线           gpio1.6        gpio1.13
  led-wps     WPS            gpio0.5        gpio0.6

The script is node-aware: it only rewrites the `gpios` line inside the matching
leds node, verifies the expected old GPIO before replacing, and aborts loudly
if the DTS layout no longer matches (so a broken/upstream-drifted tree fails
the build instead of producing a random LED mapping).

Usage:
    python3 fix_g7615v2_leds.py [dts_path]
"""

import re
import sys
import pathlib

DEFAULT_DTS = (
    "target/linux/zte/files/arch/arm64/boot/dts/zte/"
    "zx279133-zte-g7615v2.dts"
)

# node label anchor -> (expected old gpio expression, new gpio expression)
FIXES = {
    "led_power: led-power": (
        "<&gpio1 13 GPIO_ACTIVE_LOW>",
        "<&gpio1 6 GPIO_ACTIVE_LOW>",
    ),
    "led-wlan": (
        "<&gpio1 6 GPIO_ACTIVE_LOW>",
        "<&gpio1 13 GPIO_ACTIVE_LOW>",
    ),
    "led-wps": (
        "<&gpio0 5 GPIO_ACTIVE_LOW>",
        "<&gpio0 6 GPIO_ACTIVE_LOW>",
    ),
}


def fix_node(text: str, anchor: str, old: str, new: str) -> str:
    # Match the node block: anchor { ... \n\t\t};
    pat = re.compile(
        r"(?P<head>" + re.escape(anchor) + r"\s*\{)(?P<body>.*?)(\n\t\t\};)",
        re.S,
    )
    m = pat.search(text)
    if not m:
        sys.exit(f"[led-fix] node not found: {anchor!r}")

    body = m.group("body")
    old_line = f"gpios = {old};"
    new_line = f"gpios = {new};"

    if old_line not in body:
        if new_line in body:
            return text  # already fixed
        sys.exit(f"[led-fix] {anchor}: expected {old_line} not found in node block")

    body2 = body.replace(old_line, new_line, 1)
    return text[: m.start("body")] + body2 + text[m.end("body") :]


def main() -> None:
    dts = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DTS)
    if not dts.is_file():
        sys.exit(f"[led-fix] DTS not found: {dts}")

    text = dts.read_text(encoding="utf-8")
    for anchor, (old, new) in FIXES.items():
        text = fix_node(text, anchor, old, new)

    dts.write_text(text, encoding="utf-8")
    print(f"[led-fix] LEDs patched in {dts}")

    # Final sanity check: re-read and assert the new mapping.
    text = dts.read_text(encoding="utf-8")
    expected = {
        "led_power: led-power": "<&gpio1 6 GPIO_ACTIVE_LOW>",
        "led-wlan": "<&gpio1 13 GPIO_ACTIVE_LOW>",
        "led-wps": "<&gpio0 6 GPIO_ACTIVE_LOW>",
    }
    for anchor, gpio in expected.items():
        m = re.search(
            re.escape(anchor) + r"\s*\{(.*?)(\n\t\t\};)", text, re.S
        )
        if not m or f"gpios = {gpio};" not in m.group(1):
            sys.exit(f"[led-fix] verification failed for {anchor}: {gpio}")
    print("[led-fix] verification OK: power=gpio1.6, wlan=gpio1.13, wps=gpio0.6")


if __name__ == "__main__":
    main()
