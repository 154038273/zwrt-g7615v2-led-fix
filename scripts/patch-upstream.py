#!/usr/bin/env python3
"""Apply minimal, idempotent compatibility patches to the checked-out upstream fxfall/ZWRT tree.

Current patches:
  1. scripts/ubinize-image.sh:
     Fix `--part <name>=<image>[=<size>]` parsing when `<image>` contains `=`
     (e.g. `root.squashfs+pkg=<hash>` under CONFIG_TARGET_PER_DEVICE_ROOTFS=y,
     used by `Build/ubinize-rootfs-tar` for ZTE ZXHN G7615).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

OLD_UBINIZE_BLOCK = """\t\timage="${part%%=*}"
\t\tif [ "${image#:}" != "$image" ]; then
\t\t\tvoltype=static
\t\t\timage="${image#:}"
\t\tfi
\t\tprev="$part"
\t\tpart="${part#*=}"
\t\t[ "$prev" = "$part" ] && part=
"""

NEW_UBINIZE_BLOCK = """\t\tif [ -f "${part#:}" ]; then
\t\t\timage="$part"
\t\t\tpart=
\t\telse
\t\t\tcand="${part%=*}"
\t\t\tif [ "$cand" != "$part" ] && [ -f "${cand#:}" ]; then
\t\t\t\timage="$cand"
\t\t\t\tpart="${part##*=}"
\t\t\telse
\t\t\t\timage="${part%%=*}"
\t\t\t\tprev="$part"
\t\t\t\tpart="${part#*=}"
\t\t\t\t[ "$prev" = "$part" ] && part=
\t\t\tfi
\t\tfi
\t\tif [ "${image#:}" != "$image" ]; then
\t\t\tvoltype=static
\t\t\timage="${image#:}"
\t\tfi
"""


def patch_ubinize_image(zwrt_dir: Path) -> None:
    target = zwrt_dir / "scripts" / "ubinize-image.sh"
    if not target.is_file():
        raise FileNotFoundError(f"Expected upstream script not found: {target}")

    content = target.read_text(encoding="utf-8")
    if NEW_UBINIZE_BLOCK in content or 'if [ -f "${part#:}" ]; then' in content:
        print(f"[OK] {target} already handles '=' in --part paths; skipping.")
        return

    if OLD_UBINIZE_BLOCK not in content:
        print(
            f"[WARN] {target} no longer matches expected upstream snippet "
            "(upstream may have already refactored it); skipping patch."
        )
        return

    updated = content.replace(OLD_UBINIZE_BLOCK, NEW_UBINIZE_BLOCK, 1)
    target.write_text(updated, encoding="utf-8")
    subprocess.run(["sh", "-n", str(target)], check=True)
    print(f"[OK] Patched {target} to handle '=' in --part image paths (PER_DEVICE_ROOTFS).")


def enable_leds_pwm(zwrt_dir: Path) -> None:
    """Enable the leds-pwm driver in the ZTE target kernel config.

    The G7615V2 "fiber access" lamp is registered as a pwm-leds device
    (see fix_g7615v2_leds.py); the target baseline leaves CONFIG_LEDS_PWM
    unset, so the DTS node would not bind. Flip it to built-in. PWM channel 1
    stays owned by regulator-cpu; this only enables the shared leds-pwm driver.
    """
    configs = sorted(
        p for pat in ("target/linux/zte/*/config-*", "target/linux/zte/config-*")
        for p in zwrt_dir.glob(pat) if p.is_file()
    )
    if not configs:
        raise FileNotFoundError("No zte target kernel config-* found in upstream tree")

    for cfg in configs:
        text = cfg.read_text(encoding="utf-8")
        if "CONFIG_LEDS_PWM=y" in text:
            print(f"[OK] {cfg} already has CONFIG_LEDS_PWM=y; skipping.")
            continue
        if "# CONFIG_LEDS_PWM is not set" in text:
            text = text.replace(
                "# CONFIG_LEDS_PWM is not set", "CONFIG_LEDS_PWM=y", 1)
            cfg.write_text(text, encoding="utf-8")
            print(f"[OK] {cfg}: CONFIG_LEDS_PWM=y (leds-pwm built-in).")
        else:
            print(f"[WARN] {cfg}: CONFIG_LEDS_PWM line not found; leaving as-is.")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <zwrt_dir>", file=sys.stderr)
        return 2

    zwrt_dir = Path(sys.argv[1])
    patch_ubinize_image(zwrt_dir)
    enable_leds_pwm(zwrt_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
