#!/usr/bin/env python3
"""
Plan A: extend the native zte-pond daemon to drive the net (broadband) LED
from the local WAN dial state, instead of the PON service-ready flag.

State machine (net LED, role `net`):
  2 = solid : interface `network.interface.wan` is up and has an IPv4 address
  1 = blink : pending (dialing) or up without an address yet
  0 = off   : down / not dialing

This does NOT add a second daemon or a shell polling loop: it reads the
existing netifd ubus object from the in-tree native zte-pond C daemon, reusing
the daemon's existing 1 s LED poll cadence and its existing LED apply path.
A missing/unavailable ubus object retains the last cached state so the lamp
does not flap on transient lookup failures.

Source selection is opt-in via `/etc/config/pon`:
    option net_led 'wan'   # follow WAN dial state (this ONT)
    option net_led 'pon'   # upstream default: follow PON service-ready

Upstream default behavior is left unchanged; our firmware ships `wan` in
files/pon.config.

The script is idempotent and aborts loudly if the upstream source no longer
matches.

Usage:
    python3 patch_pon_wan_net_led.py <zwrt_dir>
"""

from __future__ import annotations

import sys
from pathlib import Path

PKG_REL = "package/zte/zte-pon-tools"


def replace1(text: str, old: str, new: str, label: str) -> str:
    """Replace one exact occurrence; idempotent if `new` already present."""
    if new in text:
        return text
    if old not in text:
        sys.exit(f"[pon-wan-led] anchor not found: {label}")
    return text.replace(old, new, 1)


# ---------------------------------------------------------------------------
# zte_pond.h
# ---------------------------------------------------------------------------

H_CFG_ANCHOR = "\tchar netdev[16];\n"
H_CFG_ADD = H_CFG_ANCHOR + (
    "\tchar net_led_source[16]; /* \"pon\" (default) | \"wan\" (WAN dial state) */\n"
)

H_CTX_ANCHOR = "\tbool led_net_uci_owned;\n"
H_CTX_ADD = H_CTX_ANCHOR + (
    "\tint8_t led_net_wan_mode;    /* -1 unknown, 0 off, 1 dialing, 2 online */\n"
    "\tuint64_t next_net_wan_poll_ms;\n"
)


def patch_header(text: str) -> str:
    text = replace1(text, H_CFG_ANCHOR, H_CFG_ADD, "cfg netdev field")
    text = replace1(text, H_CTX_ANCHOR, H_CTX_ADD, "ctx net uci-owned field")
    return text


# ---------------------------------------------------------------------------
# uci_cfg.c
# ---------------------------------------------------------------------------

CFG_DEFAULT_ANCHOR = (
    "\telse\n"
    "\t\tsnprintf(out->netdev, sizeof(out->netdev), \"pon\");\n"
)
CFG_DEFAULT_ADD = CFG_DEFAULT_ANCHOR + (
    "\tsnprintf(out->net_led_source, sizeof(out->net_led_source), \"pon\");\n"
)

CFG_APPLY_ANCHOR = (
    "\t} else if ((!strcmp(key, \"device\") || !strcmp(key, \"netdev\") ||\n"
    "\t\t    !strcmp(key, \"pon_netdev\")) && *val) {\n"
    "\t\tsnprintf(cfg->netdev, sizeof(cfg->netdev), \"%s\", val);\n"
)
CFG_APPLY_ADD = (
    "\t} else if (!strcmp(key, \"net_led\") && *val) {\n"
    "\t\tif (!strcasecmp(val, \"wan\"))\n"
    "\t\t\tsnprintf(cfg->net_led_source, sizeof(cfg->net_led_source),\n"
    "\t\t\t\t \"wan\");\n"
    "\t\telse\n"
    "\t\t\tsnprintf(cfg->net_led_source, sizeof(cfg->net_led_source),\n"
    "\t\t\t\t \"pon\");\n"
) + CFG_APPLY_ANCHOR


def patch_uci_cfg(text: str) -> str:
    text = replace1(text, CFG_DEFAULT_ANCHOR, CFG_DEFAULT_ADD, "cfg default netdev")
    text = replace1(text, CFG_APPLY_ANCHOR, CFG_APPLY_ADD, "apply net_led branch")
    return text


# ---------------------------------------------------------------------------
# main.c
# ---------------------------------------------------------------------------

MAIN_INCLUDE_ANCHOR = "#include <dirent.h>\n"
MAIN_INCLUDE_ADD = (
    "#include <libubus.h>\n"
    "#include <libubox/blobmsg.h>\n"
) + MAIN_INCLUDE_ANCHOR

MAIN_INIT_ANCHOR = "\tctx->led_net_mode = -1;\n"
MAIN_INIT_ADD = MAIN_INIT_ANCHOR + (
    "\tctx->led_net_wan_mode = -1;\n"
    "\tctx->next_net_wan_poll_ms = 0;\n"
)

HELPER_ANCHOR = "static void pon_leds_update_net(struct zte_pond_ctx *ctx)\n"

HELPER_BLOCK = """\
/*
 * WAN dial-state source for the net (broadband) LED. Reads the existing
 * netifd ubus object; no shell polling and no second daemon.
 */
enum { WAN_IF_UP, WAN_IF_PENDING, WAN_IF_V4, __WAN_IF_MAX };
static const struct blobmsg_policy wan_if_policy[] = {
\t[WAN_IF_UP]      = { .name = "up",       .type = BLOBMSG_TYPE_BOOL },
\t[WAN_IF_PENDING] = { .name = "pending", .type = BLOBMSG_TYPE_BOOL },
\t[WAN_IF_V4]      = { .name = "ipv4-address", .type = BLOBMSG_TYPE_ARRAY },
};

struct wan_if_cb_data {
\tbool up;
\tbool pending;
\tbool v4;
};

static void wan_if_cb(struct ubus_request *req, int type,
\t\t      struct blob_attr *msg)
{
\tstruct wan_if_cb_data *d = req->priv;
\tstruct blob_attr *tb[__WAN_IF_MAX];

\t(void)type;
\tif (!msg || !d)
\t\treturn;
\tmemset(tb, 0, sizeof(tb));
\tif (blobmsg_parse(wan_if_policy, __WAN_IF_MAX, tb,
\t\t\t  blob_data(msg), blob_len(msg)) != 0)
\t\treturn;
\tif (tb[WAN_IF_UP])
\t\td->up = blobmsg_get_bool(tb[WAN_IF_UP]);
\tif (tb[WAN_IF_PENDING])
\t\td->pending = blobmsg_get_bool(tb[WAN_IF_PENDING]);
\tif (tb[WAN_IF_V4])
\t\td->v4 = blobmsg_data_len(tb[WAN_IF_V4]) > 0;
}

static int wan_if_link_mode(struct zte_pond_ctx *ctx)
{
\tstruct ubus_context *ub;
\tstruct wan_if_cb_data d = { 0 };
\tstruct blob_buf b = { 0 };
\tuint32_t id = 0;
\tint ret = -1;

\t(void)ctx;
\tub = ubus_connect(NULL);
\tif (!ub)
\t\treturn -1;
\tblob_buf_init(&b, 0);
\tif (ubus_lookup_id(ub, "network.interface.wan", &id) != UBUS_STATUS_OK)
\t\tgoto out;
\tif (ubus_invoke(ub, id, "status", b.head, wan_if_cb, &d, 1000) !=
\t    UBUS_STATUS_OK)
\t\tgoto out;
\tif (d.up && d.v4)
\t\tret = 2;
\telse if (d.pending || (d.up && !d.v4))
\t\tret = 1;
\telse
\t\tret = 0;
out:
\tblob_buf_free(&b);
\tubus_free(ub);
\treturn ret;
}

static int net_mode_for_source(struct zte_pond_ctx *ctx, int8_t pon_net_mode)
{
\tint w;
\tuint64_t now_ms;

\tif (strcasecmp(ctx->cfg.net_led_source, "wan") != 0)
\t\treturn pon_net_mode;

\tnow_ms = zte_mono_ms();
\tif (now_ms < ctx->next_net_wan_poll_ms && ctx->led_net_wan_mode >= 0)
\t\treturn ctx->led_net_wan_mode;
\tctx->next_net_wan_poll_ms = now_ms + 1000ULL;
\tw = wan_if_link_mode(ctx);
\tif (w >= 0)
\t\tctx->led_net_wan_mode = w;
\treturn ctx->led_net_wan_mode >= 0 ? ctx->led_net_wan_mode : 0;
}

"""

# Three upstream net_mode computations to reroute through net_mode_for_source.
MAIN_NET_UPDATE = (
    "\tnet_mode = (ctx->channel_available && ctx->service_ready) ? 2 : 0;\n"
)
MAIN_NET_UPDATE_NEW = (
    "\tnet_mode = net_mode_for_source(ctx,\n"
    "\t\t(ctx->channel_available && ctx->service_ready) ? 2 : 0);\n"
)

MAIN_NET_EPON = (
    "\t\tnet_mode = (mpcp_up &&\n"
    "\t\t\t    (ctx->service_ready || info.service_ready)) ? 2 : 0;\n"
)
MAIN_NET_EPON_NEW = (
    "\t\tnet_mode = net_mode_for_source(ctx,\n"
    "\t\t\t(mpcp_up && (ctx->service_ready || info.service_ready)) ? 2 : 0);\n"
)

MAIN_NET_XGPON = (
    "\tnet_mode = (ctx->channel_available &&\n"
    "\t\t    (ctx->service_ready || info.service_ready)) ? 2 : 0;\n"
)
MAIN_NET_XGPON_NEW = (
    "\tnet_mode = net_mode_for_source(ctx,\n"
    "\t\t(ctx->channel_available &&\n"
    "\t\t (ctx->service_ready || info.service_ready)) ? 2 : 0);\n"
)


def patch_main(text: str) -> str:
    text = replace1(text, MAIN_INCLUDE_ANCHOR, MAIN_INCLUDE_ADD, "main includes")
    text = replace1(text, MAIN_INIT_ANCHOR, MAIN_INIT_ADD, "main led init")
    text = replace1(text, HELPER_ANCHOR, HELPER_BLOCK + HELPER_ANCHOR,
                    "insert wan helper block")
    text = replace1(text, MAIN_NET_UPDATE, MAIN_NET_UPDATE_NEW, "update_net net_mode")
    text = replace1(text, MAIN_NET_EPON, MAIN_NET_EPON_NEW, "EPON net_mode")
    text = replace1(text, MAIN_NET_XGPON, MAIN_NET_XGPON_NEW, "XG-PON net_mode")
    return text


# ---------------------------------------------------------------------------
# Makefiles
# ---------------------------------------------------------------------------

PKG_DEPENDS_OLD = (
    "DEPENDS:=@TARGET_zte +zte-core +kmod-zte-npu-pon +kmod-i2c-gpio +zlib"
)
PKG_DEPENDS_NEW = PKG_DEPENDS_OLD + " +libubox +libubus"

SRC_LINK_OLD = (
    "zte-pond: $(POND_OBJS)\n"
    "\t$(LD_CC) $(LDFLAGS) -o $@ $(POND_OBJS) -lm\n"
)
SRC_LINK_NEW = (
    "zte-pond: $(POND_OBJS)\n"
    "\t$(LD_CC) $(LDFLAGS) -o $@ $(POND_OBJS) -lubox -lubus -lm\n"
)

PON_CONFIG_ANCHOR = "\toption led 'on'\n"
PON_CONFIG_ADD = PON_CONFIG_ANCHOR + "\toption net_led 'wan'\n"


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    pkg = root / PKG_REL
    if not pkg.is_dir():
        sys.exit(f"[pon-wan-led] package not found: {pkg}")

    header = pkg / "src/zte_pond.h"
    uci = pkg / "src/uci_cfg.c"
    mainc = pkg / "src/main.c"
    makefile = pkg / "Makefile"
    src_makefile = pkg / "src/Makefile"
    pon_config = pkg / "files/pon.config"

    t = patch_header(header.read_text(encoding="utf-8"))
    header.write_text(t, encoding="utf-8")

    t = patch_uci_cfg(uci.read_text(encoding="utf-8"))
    uci.write_text(t, encoding="utf-8")

    t = patch_main(mainc.read_text(encoding="utf-8"))
    mainc.write_text(t, encoding="utf-8")

    t = makefile.read_text(encoding="utf-8")
    t = replace1(t, PKG_DEPENDS_OLD, PKG_DEPENDS_NEW, "package DEPENDS")
    makefile.write_text(t, encoding="utf-8")

    t = src_makefile.read_text(encoding="utf-8")
    t = replace1(t, SRC_LINK_OLD, SRC_LINK_NEW, "zte-pond link flags")
    src_makefile.write_text(t, encoding="utf-8")

    t = pon_config.read_text(encoding="utf-8")
    t = replace1(t, PON_CONFIG_ANCHOR, PON_CONFIG_ADD, "pon.config net_led")
    pon_config.write_text(t, encoding="utf-8")

    print("[pon-wan-led] net LED follows WAN dial state (net_led=wan)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
