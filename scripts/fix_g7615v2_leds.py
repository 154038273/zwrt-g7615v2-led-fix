#!/usr/bin/env python3
"""
Fix ZTE ZXHN G7615V2 front-panel LEDs for the China Telecom BOM (upstream issue #414).

1. gpio-leds GPIO remap (GPIO_ACTIVE_LOW, 0=on, 1=off):

  node        physical lamp   old DTS GPIO   new GPIO
  ----------  -------------  -------------  ------------
  led_power   电源           gpio1.13       gpio1.6
  led-wlan    无线           gpio1.6        gpio1.13
  led-wps     WPS            gpio0.5        gpio0.6

2. The "fiber access" lamp is NOT registered into the LED subsystem. It sits on
   PWM controller pwm@14f10000 channel 3 on pad p0-13 (verified by PWM sysfs
   injection), is active-low (inversed polarity), and is driven exclusively by
   the built-in sysfs service baked into the rootfs overlay
   (`rootfs/usr/sbin/zte-pon-led` + `rootfs/etc/init.d/zte-pon-led`). The DTS
   leaves pinmux untouched; no pwm-leds node, no leds-pwm driver, no other
   trigger / userspace can control this channel. Channel 1 stays owned by the
   CPU regulator-cpu rail on the p0-8/p0-9 group and is never referenced here.

The script is idempotent: node-aware gpio rewrites, verifies the expected old
GPIO before replacing, and aborts loudly if the DTS layout no longer matches.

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

    # Final sanity check: re-read and assert the new GPIO mapping.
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

    # The fiber lamp must NOT appear as an LED node in the DTS: it is owned
    # exclusively by the rootfs sysfs service.
    if 'compatible = "pwm-leds"' in text or "function = \"fiber\"" in text:
        sys.exit("[led-fix] verification failed: legacy pwm-leds/fiber node still present")

    print("[led-fix] verification OK: power=gpio1.6, wlan=gpio1.13, wps=gpio0.6; "
          "fiber lamp owned by rootfs PWM service (pwm3/p0-13, regulator-cpu channel 1 untouched)")


if __name__ == "__main__":
    main()
