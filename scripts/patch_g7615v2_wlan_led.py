#!/usr/bin/env python3
"""
Seed the WLAN lamp as a factory-default netdev LED, mirroring the LAN1..4
port LEDs on the ZTE ZXHN G7615V2 (vid=77).

On this ONT the front-panel WLAN lamp (green:wlan, gpio1.13) ships upstream
with the DTS-native `phy0tpt` trigger. This patch does NOT touch the DTS:
it adds a default `config led` section through the existing board LED
reconcile pipeline (`99-zte-leds-sync` -> /etc/config/system), the same
path that seeds the LAN sockets.

Baked default (factory fresh / after reset), still editable in LuCI:

    sysfs  green:wlan
    trigger netdev
    dev     phy0-ap0   (2.4G AP; one LED = one netdev, no 5G entry)
    mode    link tx rx

The reconcile helper `add_netdev_led` skips the entry when a WLAN LED is
already configured for green:wlan, so a later LuCI change is never clobbered.
No custom daemon or polling loop is added.

The script is idempotent and aborts loudly if the upstream sync layout no
longer matches.

Usage:
    python3 patch_g7615v2_wlan_led.py <zwrt_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

SYNC_REL = (
    "target/linux/zte/zx279133/base-files/etc/uci-defaults/"
    "99-zte-leds-sync"
)

MARKER = "# Seed the WLAN lamp (2.4G AP) as a netdev link/tx/rx default"

WLAN_SEED_BLOCK = """\
\t# Seed the WLAN lamp (2.4G AP) as a netdev link/tx/rx default, mirroring
\t# the LAN port LEDs. One LED binds one netdev, so only the 2G AP is
\t# seeded; the section stays editable in LuCI. Reconcile skips it if a
\t# WLAN LED is already configured for green:wlan.
\twlan_led=""
\tfor cand in /sys/class/leds/*:wlan; do
\t\t[ -e "$cand" ] && { wlan_led="$cand"; break; }
\tdone
\t[ -n "$wlan_led" ] && add_netdev_led "wlan" "WIFI2G" "${wlan_led##*/}" "phy0-ap0" "link tx rx"

"""

# Anchor: the final commit line at the end of the sync script. Insert the
# WLAN seed just before it, after the LAN1..4 discovery loop.
COMMIT_ANCHOR = '[ "$CHANGED" = "1" ] && uci -q commit system\n'


def patch_sync(text: str) -> str:
    if MARKER in text:
        return text  # already injected

    if COMMIT_ANCHOR not in text:
        sys.exit("[wlan-led] final commit line not found in 99-zte-leds-sync")

    return text.replace(COMMIT_ANCHOR, WLAN_SEED_BLOCK + COMMIT_ANCHOR, 1)


def verify(text: str) -> None:
    checks = {
        "wlan seed marker": MARKER in text,
        "wlan section key": 'add_netdev_led "wlan"' in text,
        "wlan sysfs discovery": "/sys/class/leds/*:wlan" in text,
        "2G AP device": '"phy0-ap0"' in text,
        "mode link tx rx": '"link tx rx"' in text,
        "helper still present": "add_netdev_led()" in text,
    }
    for label, ok in checks.items():
        if not ok:
            sys.exit(f"[wlan-led] verification failed: {label}")


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    sync = root / SYNC_REL
    if not sync.is_file():
        sys.exit(f"[wlan-led] sync script not found: {sync}")

    text = patch_sync(sync.read_text(encoding="utf-8"))
    verify(text)
    sync.write_text(text, encoding="utf-8")

    print("[wlan-led] OK: factory default green:wlan = netdev phy0-ap0 link tx rx (2G, LuCI-editable)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
