#!/usr/bin/env python3
"""
Fix ZTE ZXHN G7615V2 front-panel LEDs for the China Telecom BOM (upstream issue #414).

1. gpio-leds GPIO remap (GPIO_ACTIVE_LOW, 0=on, 1=off):

  node        physical lamp   old DTS GPIO   new GPIO
  ----------  -------------  -------------  ------------
  led_power   电源           gpio1.13       gpio1.6
  led-wlan    无线           gpio1.6        gpio1.13
  led-wps     WPS            gpio0.5        gpio0.6

2. pwm-leds node for the "fiber access" lamp:
   It sits on PWM controller pwm@14f10000 channel 3 (channel 1 is the CPU
   regulator-cpu rail and must NOT be touched). The fiber pad p0-12 is added
   to the pwm_pins group; p0-8/p0-9 stay released to fttr_i2c. The pad keeps
   its PWM mux (no GPIO repurpose): the channel is only registered as an LED
   through the LED subsystem, so PWM dimming (0..255 brightness) is kept.

   The leds-pwm driver itself is enabled by patch-upstream.py in the target
   kernel config (CONFIG_LEDS_PWM=y); this script only lays out the DTS node.

The script is idempotent: node-aware gpio rewrites, verifies the expected old
GPIO before replacing, aborts loudly if the DTS layout no longer matches, and
inserts the pwm-leds sibling only once.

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

PWM_HDR_INCLUDE = "#include <dt-bindings/pwm/pwm.h>"

# Sibling of the existing `leds { compatible = "gpio-leds"; }` node.
PWM_LEDS_NODE = """\
\tpwm-leds {
\t\tcompatible = "pwm-leds";

\t\tfiber {
\t\t\tcolor = <LED_COLOR_ID_GREEN>;
\t\t\tfunction = "fiber";
\t\t\tpwms = <&pwm 3 1000000 PWM_POLARITY_INVERTED>;
\t\t\tmax-brightness = <255>;
\t\t\tdefault-state = "on";
\t\t};
\t};
"""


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


def ensure_pwm_include(text: str) -> str:
    if "dt-bindings/pwm/pwm.h" in text:
        return text
    anchor = "#include <dt-bindings/leds/common.h>"
    if anchor not in text:
        sys.exit("[led-fix] cannot locate leds/common.h include to add pwm.h")
    return text.replace(anchor, anchor + "\n" + PWM_HDR_INCLUDE, 1)


def ensure_pwm_pins_pad(text: str) -> str:
    # Keep the fiber LED pad p0-12 inside the PWM pin group alongside the CPU
    # rail pad p0-13; p0-8/p0-9 remain released to fttr_i2c. Only the pad list
    # is touched, no other pinmux change.
    m = re.search(
        r"(?P<head>&pwm_pins \{\s*\n\t+pins = )(?P<list>[^;]+)(?P<tail>;)",
        text,
    )
    if not m:
        sys.exit("[led-fix] &pwm_pins node not found; cannot keep fiber pad in PWM group")
    pins = re.findall(r'"p0-\d+"', m.group("list"))
    if '"p0-12"' in pins:
        return text  # fiber pad already in the PWM group
    if '"p0-13"' not in pins:
        sys.exit(f"[led-fix] unexpected pwm_pins list {pins}; expected p0-13")
    new_list = '"p0-12", "p0-13"'
    return text[: m.start("list")] + new_list + text[m.end("list") :]


def add_pwm_leds_node(text: str) -> str:
    if 'compatible = "pwm-leds"' in text:
        return text  # already added

    # Locate the gpio-leds node, then insert the pwm-leds sibling after its close.
    m = re.search(
        r"\tleds \{\n\t\tcompatible = \"gpio-leds\";.*?\n\t\};",
        text,
        re.S,
    )
    if not m:
        sys.exit("[led-fix] gpio-leds node not found; cannot insert pwm-leds sibling")

    block = PWM_LEDS_NODE.rstrip("\n")
    return text[: m.end()] + "\n\n" + block + text[m.end() :]


def main() -> None:
    dts = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DTS)
    if not dts.is_file():
        sys.exit(f"[led-fix] DTS not found: {dts}")

    text = dts.read_text(encoding="utf-8")
    for anchor, (old, new) in FIXES.items():
        text = fix_node(text, anchor, old, new)
    text = ensure_pwm_include(text)
    text = ensure_pwm_pins_pad(text)
    text = add_pwm_leds_node(text)

    dts.write_text(text, encoding="utf-8")
    print(f"[led-fix] LEDs patched in {dts}")

    # Final sanity check: re-read and assert the new mapping + pwm-leds node.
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

    m_pins = re.search(r"&pwm_pins \{\s*\n\t+pins = [^;]+;", text)
    if not m_pins or '"p0-12"' not in m_pins.group(0):
        sys.exit("[led-fix] verification failed: fiber pad p0-12 not in pwm_pins")
    if "dt-bindings/pwm/pwm.h" not in text:
        sys.exit("[led-fix] verification failed: pwm.h include missing")
    if 'compatible = "pwm-leds"' not in text:
        sys.exit("[led-fix] verification failed: pwm-leds node missing")
    if "function = \"fiber\"" not in text:
        sys.exit("[led-fix] verification failed: fiber LED function missing")
    if "<&pwm 3 1000000 PWM_POLARITY_INVERTED>" not in text:
        sys.exit("[led-fix] verification failed: fiber PWM channel 3 mapping missing")
    # Note: PWM channel 1 belongs to regulator-cpu (defined in the zx279133
    # .dtsi, not this board DTS); this script never references or repurposes it.

    print("[led-fix] verification OK: power=gpio1.6, wlan=gpio1.13, wps=gpio0.6, "
          "fiber=pwm3/p0-12 (pwm-leds, regulator-cpu channel 1 untouched)")


if __name__ == "__main__":
    main()
