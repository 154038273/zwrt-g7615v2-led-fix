#!/usr/bin/env python3
"""
WPS session feedback lamp for the ZTE ZXHN G7615V2 (vid=77).

The WPS lamp (`green:wps`, gpio0.6) ships with no LED trigger and goes dark for
the whole PBC session. There is no kernel WPS LED trigger and hostapd exposes
no "session active" query, so the state has to be derived in userspace.

This extends the existing rc.button/wps -> rc.wps chain only (no new resident
daemon, no kernel kmod):

  - `/etc/wps-led.sh on`  : start PBC -> blink the WPS lamp (timer trigger).
  - one-shot watcher      : stops blinking on WPS success (`wps_credentials`
                            ubus event) or once both radios report
                            `WPS-TIMEOUT`, with a 150 s hard fallback cap.
  - `/etc/wps-led.sh off` : extinguish the lamp.

The hook lives in `40-wps_ap` (the AP-side PBC starter already shipped by the
wifi-scripts package); `50-wps_sta` is left untouched. The watcher exits after
the session ends, so nothing stays running.

The script is idempotent and aborts loudly if the upstream layout no longer
matches.

Usage:
    python3 patch_g7615v2_wps_led.py <zwrt_dir>
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

WIFI_SCRIPTS_REL = "package/network/config/wifi-scripts/files"
HELPER_REL = "etc/wps-led.sh"
AP_SCRIPT_REL = "etc/rc.wps/40-wps_ap"

HELPER_SCRIPT = """\
#!/bin/sh
# WPS session feedback lamp for ZTE ZXHN G7615V2.
# Hooked into the existing rc.wps chain; this is a one-shot helper, not a
# resident daemon. On PBC start the WPS lamp blinks; it goes out when the
# session ends (success via wps_credentials, or both radios time out), with a
# hard fallback cap.

LED=/sys/class/leds/green:wps
BLINK_MS=250
MAX_SEC=150

led_on() {
\t[ -e "$LED" ] || return 0
\techo timer > "$LED/trigger"
\techo "$BLINK_MS" > "$LED/delay_on"
\techo "$BLINK_MS" > "$LED/delay_off"
\techo 1 > "$LED/brightness"
}

led_off() {
\t[ -e "$LED" ] || return 0
\techo none > "$LED/trigger"
\techo 0 > "$LED/brightness"
}

watch_session() {
\tlocal start to0_base to1_base to0 to1 cred_pid
\tstart=$(date +%s)
\tto0_base=$(logread 2>/dev/null | grep -c "phy0-ap0: WPS-TIMEOUT")
\tto1_base=$(logread 2>/dev/null | grep -c "phy1-ap0: WPS-TIMEOUT")

\tubus -S listen wps_credentials 2>/dev/null | while read _creds; do
\t\tled_off
\t\texit 0
\tdone &
\tcred_pid=$!

\twhile :; do
\t\t[ "$(($(date +%s) - start))" -ge "$MAX_SEC" ] && break
\t\tto0=$(logread 2>/dev/null | grep -c "phy0-ap0: WPS-TIMEOUT")
\t\tto1=$(logread 2>/dev/null | grep -c "phy1-ap0: WPS-TIMEOUT")
\t\t[ "$to0" -gt "$to0_base" ] && [ "$to1" -gt "$to1_base" ] && break
\t\tsleep 1
\tdone
\tkill "$cred_pid" 2>/dev/null
\tled_off
}

case "$1" in
\ton)
\t\tled_on
\t\tsetsid sh "$0" watch_session </dev/null >/dev/null 2>&1 &
\t\t;;
\toff)
\t\tled_off
\t\t;;
\twatch_session)
\t\twatch_session
\t\t;;
esac
"""

AP_ORIGINAL_TAIL = (
    "[ \"$SEEN\" -ge 3 ] && exit 1\n"
    "wps_done=0\n"
    "ubusobjs=\"$( ubus -S list hostapd.* )\"\n"
    "for ubusobj in $ubusobjs; do\n"
    "\tubus -S call $ubusobj wps_start && wps_done=1\n"
    "done\n"
    "[ $wps_done = 1 ]\n"
)

AP_PATCHED_TAIL = (
    "[ \"$SEEN\" -ge 3 ] && exit 1\n"
    "wps_done=0\n"
    "ubusobjs=\"$( ubus -S list hostapd.* )\"\n"
    "for ubusobj in $ubusobjs; do\n"
    "\tubus -S call $ubusobj wps_start && wps_done=1\n"
    "done\n"
    "[ $wps_done = 1 ] || exit 1\n"
    "/etc/wps-led.sh on\n"
)


def write_helper(files: Path) -> None:
    helper = files / HELPER_REL
    if helper.is_file():
        return  # already injected
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(HELPER_SCRIPT, encoding="utf-8")
    os.chmod(helper, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP |
             stat.S_IROTH | stat.S_IXOTH)


def patch_ap_script(text: str) -> str:
    if "/etc/wps-led.sh on" in text:
        return text  # already patched
    if AP_ORIGINAL_TAIL not in text:
        sys.exit("[wps-led] 40-wps_ap tail not in expected upstream form")
    return text.replace(AP_ORIGINAL_TAIL, AP_PATCHED_TAIL, 1)


def verify(files: Path) -> None:
    helper = files / HELPER_REL
    if not helper.is_file():
        sys.exit("[wps-led] helper not written")
    mode = helper.stat().st_mode
    if not (mode & stat.S_IXUSR):
        sys.exit("[wps-led] helper is not executable")

    ap = files / AP_SCRIPT_REL
    text = ap.read_text(encoding="utf-8")
    if "/etc/wps-led.sh on" not in text:
        sys.exit("[wps-led] 40-wps_ap not hooked to wps-led.sh")
    if "wps_done" not in text:
        sys.exit("[wps-led] 40-wps_ap upstream flow altered unexpectedly")


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    files = root / WIFI_SCRIPTS_REL
    if not files.is_dir():
        sys.exit(f"[wps-led] wifi-scripts files dir not found: {files}")

    write_helper(files)

    ap = files / AP_SCRIPT_REL
    text = patch_ap_script(ap.read_text(encoding="utf-8"))
    ap.write_text(text, encoding="utf-8")

    verify(files)
    print("[wps-led] OK: green:wps blinks during PBC, off on success/timeout/fallback")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
