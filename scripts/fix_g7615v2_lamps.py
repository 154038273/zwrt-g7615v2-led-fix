#!/usr/bin/env python3
"""
ZTE ZXHN G7615V2 front-panel LED overlay applied to the checked-out upstream
fxfall/ZWRT tree by the cloud-compile workflow.

Real-machine verified mapping (vid=77, this ONT):

  panel silk   physical        role/LED node    controlled by
  -----------  --------------  ---------------  --------------------------
  宽带灯       gpio1.12        led-net  / net    zte-pond net role
  光纤接入灯   PWM ch.3 p0-13  led-pon  / pon    zte-pond pon role
  光信号红灯   gpio1.11        led-los  / los    zte-pond los role
  电源灯       gpio1.6         led-power        LED subsystem (boot/upgrade)
  WLAN 灯      gpio1.13        led-wlan         phy0tpt native trigger
  WPS         gpio0.6         led-wps          native LED subsystem

Upstream next still labels gpio1.12 as `led-pon`/`pon` (mislabeled), does
not register the fiber lamp on PWM channel 3, and ships the power/wlan GPIO
assignment of the other BOM batch. This overlay:

  1. Renames the gpio1.12 node led-pon -> led-net, function "pon" -> "net".
  2. Adds a standard pwm-leds `led-pon` on PWM channel 3 (period 1 000 000 ns,
     PWM_POLARITY_INVERTED: on the real board duty = period lights the lamp).
     zte-pond then drives it natively through the "pon" role: off with no
     optical signal, blinking while registering, solid in O5.
  3. Swaps the power/wlan GPIOs for this BOM batch: power gpio1.13 -> gpio1.6,
     wlan gpio1.6 -> gpio1.13; the wlan node keeps its phy0tpt trigger.
  4. Keeps the WPS gpio0.5 -> gpio0.6 delta.
  5. Enables CONFIG_LEDS_PWM in the target kernel config.

Note: the power/wlan swap is specific to this ONT's BOM batch (upstream keeps
the opposite assignment to stay compatible with the other recorded batch).
This overlay ships a shell polling daemon? No. It does not remove phy0tpt and
does not write the PWM chip directly from userspace.

The script is idempotent and aborts loudly if the upstream DTS layout no
longer matches.

Usage:
    python3 fix_g7615v2_lamps.py <zwrt_dir>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DTS_REL = (
    "target/linux/zte/files/arch/arm64/boot/dts/zte/"
    "zx279133-zte-g7615v2.dts"
)
CONFIG_REL = "target/linux/zte/zx279133/config-7.3"

PWM_HEADER = "#include <dt-bindings/pwm/pwm.h>"

PWM_LEDS_BLOCK = """\t/*
\t * Fiber (PON registration) lamp on PWM channel 3 (pad p0-13). PWM channel
\t * 1 is reserved for the CPU regulator rail and must not be touched.
\t * Registered as a standard pwm-leds LED so zte-pond owns it through the
\t * "pon" role: off with no optical signal, blinking while registering,
\t * solid in O5. The channel is wired inversely (duty = period lights it),
\t * so request PWM_POLARITY_INVERTED to match the board.
\t */
\tpwm-leds {
\t\tcompatible = "pwm-leds";

\t\tled-pon {
\t\t\tcolor = <LED_COLOR_ID_GREEN>;
\t\t\tfunction = "pon";
\t\t\tpwms = <&pwm 3 1000000 PWM_POLARITY_INVERTED>;
\t\t\t/* zte-pond drives this as a binary on/off GPIO-style LED and writes
\t\t\t * brightness 0/1; max-brightness=1 makes "on" a full-duty cycle
\t\t\t * (max=255 would leave on=1 at only a 1/255 duty, i.e. dim). */
\t\t\tmax-brightness = <1>;
\t\t\tdefault-state = "off";
\t\t};
\t};

"""


def _fix_node_gpio(text: str, anchor: str, old: str, new: str) -> str:
    """Replace the gpios line inside one node block; node-aware and idempotent."""
    pat = re.compile(
        r"(?P<head>" + re.escape(anchor) + r"\s*\{)(?P<body>.*?)(\n\t\t\};)",
        re.S,
    )
    m = pat.search(text)
    if not m:
        sys.exit(f"[led-fix] node not found: {anchor!r}")
    body = m.group("body")
    if new in body:
        return text  # already fixed
    if old not in body:
        sys.exit(f"[led-fix] {anchor}: expected {old} not in node")
    body2 = body.replace(old, new, 1)
    return text[: m.start("body")] + body2 + text[m.end("body") :]


def patch_dts(text: str) -> str:
    # 1. pwm.h include (idempotent).
    if PWM_HEADER not in text:
        anchor = "#include <dt-bindings/input/input.h>"
        if anchor not in text:
            sys.exit("[led-fix] input.h include not found in DTS")
        text = text.replace(anchor, anchor + "\n" + PWM_HEADER, 1)

    # 2. gpio1.12: mislabeled led-pon/pon -> led-net/net (do this BEFORE adding
    #    the pwm-leds led-pon node, so the anchor is unique).
    net_block_old = (
        "\t\tled-pon {\n"
        "\t\t\tcolor = <LED_COLOR_ID_GREEN>;\n"
        "\t\t\tfunction = \"pon\";\n"
        "\t\t\tgpios = <&gpio1 12 GPIO_ACTIVE_LOW>;\n"
        "\t\t\tdefault-state = \"off\";\n"
        "\t\t};"
    )
    net_block_new = (
        "\t\tled-net {\n"
        "\t\t\tcolor = <LED_COLOR_ID_GREEN>;\n"
        "\t\t\tfunction = \"net\";\n"
        "\t\t\tgpios = <&gpio1 12 GPIO_ACTIVE_LOW>;\n"
        "\t\t\tdefault-state = \"off\";\n"
        "\t\t};"
    )
    if net_block_new in text:
        pass  # already renamed
    elif net_block_old in text:
        text = text.replace(net_block_old, net_block_new, 1)
    else:
        sys.exit("[led-fix] gpio1.12 led-pon block not in expected upstream form")

    # 3. WPS gpio0.5 -> gpio0.6.
    wps_old = "<&gpio0 5 GPIO_ACTIVE_LOW>"
    wps_new = "<&gpio0 6 GPIO_ACTIVE_LOW>"
    if wps_new not in text:
        if wps_old not in text:
            sys.exit("[led-fix] led-wps gpio0.5 not found in DTS")
        text = text.replace(wps_old, wps_new, 1)

    # 4. power/wlan swap for this BOM batch; wlan keeps its phy0tpt trigger.
    text = _fix_node_gpio(
        text, "led_power: led-power",
        "<&gpio1 13 GPIO_ACTIVE_LOW>", "<&gpio1 6 GPIO_ACTIVE_LOW>",
    )
    text = _fix_node_gpio(
        text, "led-wlan",
        "<&gpio1 6 GPIO_ACTIVE_LOW>", "<&gpio1 13 GPIO_ACTIVE_LOW>",
    )

    # 5. Insert the pwm-leds node right before reserved-memory (idempotent).
    if "pwm-leds {" not in text:
        anchor = "\treserved-memory {"
        if anchor not in text:
            sys.exit("[led-fix] reserved-memory node not found in DTS")
        text = text.replace(anchor, PWM_LEDS_BLOCK + anchor, 1)

    return text


def patch_config(text: str) -> str:
    off = "# CONFIG_LEDS_PWM is not set"
    on = "CONFIG_LEDS_PWM=y"
    if on in text:
        return text
    if off not in text:
        sys.exit("[led-fix] CONFIG_LEDS_PWM line not found in target config")
    return text.replace(off, on, 1)


def _node_body(text: str, anchor: str) -> str:
    m = re.search(
        re.escape(anchor) + r"\s*\{(.*?)(\n\t\t\};)", text, re.S
    )
    if not m:
        sys.exit(f"[led-fix] verification: node not found {anchor}")
    return m.group(1)


def verify(text: str) -> None:
    checks = {
        "led-net gpio1.12": 'led-net' in text and '<&gpio1 12 GPIO_ACTIVE_LOW>' in text,
        "net role": 'function = "net"' in text,
        "pwm-leds pon node": "pwm-leds {" in text and '<&pwm 3 1000000 PWM_POLARITY_INVERTED>' in text,
        "pon max-brightness=1": 'max-brightness = <1>;' in text,
        "wps gpio0.6": '<&gpio0 6 GPIO_ACTIVE_LOW>' in text,
        "pwm.h include": PWM_HEADER in text,
    }
    power = _node_body(text, "led_power: led-power")
    wlan = _node_body(text, "led-wlan")
    checks["power gpio1.6"] = '<&gpio1 6 GPIO_ACTIVE_LOW>' in power
    checks["wlan gpio1.13"] = '<&gpio1 13 GPIO_ACTIVE_LOW>' in wlan
    checks["wlan keeps phy0tpt"] = 'linux,default-trigger = "phy0tpt"' in wlan
    for label, ok in checks.items():
        if not ok:
            sys.exit(f"[led-fix] verification failed: {label}")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <zwrt_dir>", file=sys.stderr)
        return 2

    zwrt = Path(sys.argv[1])
    dts = zwrt / DTS_REL
    cfg = zwrt / CONFIG_REL
    if not dts.is_file():
        sys.exit(f"[led-fix] DTS not found: {dts}")
    if not cfg.is_file():
        sys.exit(f"[led-fix] config not found: {cfg}")

    dts_text = patch_dts(dts.read_text(encoding="utf-8"))
    verify(dts_text)
    dts.write_text(dts_text, encoding="utf-8")

    cfg_text = patch_config(cfg.read_text(encoding="utf-8"))
    cfg.write_text(cfg_text, encoding="utf-8")

    print("[led-fix] OK: power=gpio1.6, wlan=gpio1.13(phy0tpt), net=gpio1.12, pon=pwm3 (inverted), los=gpio1.11, wps=gpio0.6; CONFIG_LEDS_PWM=y")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
