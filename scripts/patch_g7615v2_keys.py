#!/usr/bin/env python3
"""
Bind the two physical front-panel keys on the ZTE ZXHN G7615V2 (vid=77) to the
gpio-keys input framework.

Real-machine verified pins (active-low, resting high, pressed low; probed on a
board copy, never exported in batches):

  silk          global GPIO  gpiochip/line  linux,code        label
  ------------  -----------  --------------  ----------------  ------
  WPS key       GPIO512      gpio0 line 0    KEY_WPS_BUTTON    wps
  WLAN switch   GPIO542      gpio1 line 14   KEY_RFKILL        rfkill

Action chain (already shipped by the base/wifi-scripts packages):
  - KEY_WPS_BUTTON -> BUTTON=wps    -> /etc/rc.button/wps -> /etc/rc.wps/*
    (hostapd wps_start over ubus).
  - KEY_RFKILL     -> BUTTON=rfkill -> /etc/rc.button/rfkill (the native wifi
    on/off toggle shipped in base-files). No wrapper is needed.

KEY_RFKILL is used instead of KEY_WLAN: upstream ships only the `rfkill`
handler, there is no `wlan` rc.button script, so KEY_RFKILL maps directly to
the existing toggle.

No custom daemon or polling loop is added; the keys only register as input
devices and the existing hotplug scripts perform the action.

The script is idempotent and aborts loudly if the upstream DTS layout no
longer matches.

Usage:
    python3 patch_g7615v2_keys.py <zwrt_dir>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DTS_REL = (
    "target/linux/zte/files/arch/arm64/boot/dts/zte/"
    "zx279133-zte-g7615v2.dts"
)

# button-reset node is the only pre-existing key; append the two new nodes
# right after it, still inside the keys node.
RESET_NODE_RE = re.compile(
    r"(\t\tbutton-reset \{\n(?:\t\t\t[^\n]*\n)*\t\t\};\n)",
)

NEW_KEYS_BLOCK = """\
\t\tbutton-wps {
\t\t\tlabel = "wps";
\t\t\tgpios = <&gpio0 0 GPIO_ACTIVE_LOW>;
\t\t\tlinux,code = <KEY_WPS_BUTTON>;
\t\t\tdbounce-interval = <60>;
\t\t};

\t\tbutton-rfkill {
\t\t\tlabel = "rfkill";
\t\t\tgpios = <&gpio1 14 GPIO_ACTIVE_LOW>;
\t\t\tlinux,code = <KEY_RFKILL>;
\t\t\tdbounce-interval = <60>;
\t\t};
"""


def patch_dts(text: str) -> str:
    if "button-wps" in text and "button-rfkill" in text:
        return text  # already injected

    m = RESET_NODE_RE.search(text)
    if not m:
        sys.exit("[keys] button-reset node not found in expected upstream form")

    return text[: m.end(1)] + NEW_KEYS_BLOCK + text[m.end(1):]


def verify(text: str) -> None:
    checks = {
        "wps node label": 'label = "wps"' in text,
        "wps gpio0.0": "<&gpio0 0 GPIO_ACTIVE_LOW>" in text,
        "wps keycode": "<KEY_WPS_BUTTON>" in text,
        "rfkill node label": 'label = "rfkill"' in text,
        "rfkill gpio1.14": "<&gpio1 14 GPIO_ACTIVE_LOW>" in text,
        "rfkill keycode": "<KEY_RFKILL>" in text,
        "reset still bound": "<KEY_RESTART>" in text,
    }
    for label, ok in checks.items():
        if not ok:
            sys.exit(f"[keys] verification failed: {label}")


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    dts = root / DTS_REL
    if not dts.is_file():
        sys.exit(f"[keys] DTS not found: {dts}")

    text = patch_dts(dts.read_text(encoding="utf-8"))
    verify(text)
    dts.write_text(text, encoding="utf-8")

    print("[keys] OK: WPS=gpio0.0(KEY_WPS_BUTTON), WLAN switch=gpio1.14(KEY_RFKILL) -> native rfkill toggle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
