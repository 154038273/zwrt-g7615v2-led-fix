# ZWRT 云编译 · ZTE ZXHN G7615V2（本机灯位映射验证固件）

基于上游 [fxfall/ZWRT](https://github.com/fxfall/ZWRT) `next` 分支，用 GitHub Actions
云端编译一份 G7615V2 固件。**插件基线与 [Nattsu39/ZWRT-builder](https://github.com/Nattsu39/ZWRT-builder)
保持一致**。本仓库叠加本机 BOM 灯位映射覆盖层用于真机验证；其余灯位与运行时灯效跟随上游。

## 本仓库叠加的灯位映射（真机实测 vid=77）

### 面板灯（GPIO 灯 `GPIO_ACTIVE_LOW`；光纤灯走 PWM）

| 面板灯 | 走线 | DTS 节点 / 角色 | 接管进程 |
| --- | --- | --- | --- |
| 电源灯 | gpio1.6 | `led-power` | 原生 LED 子系统（boot/upgrade） |
| WLAN 灯 | gpio1.13 | `led-wlan` | 出厂默认 netdev `phy0-ap0`（2G, link tx rx）；DTS `phy0tpt` 兜底 |
| 宽带灯 | gpio1.12 | `led-net` / `net` | `zte-pond` net 角色，按 WAN 拨号三态（未拨熄灭 / 拨号中闪 / 成功常亮） |
| 光纤接入灯 | PWM 通道 3（p0-13） | `led-pon` / `pon`，标准 `pwm-leds` | `zte-pond` pon 角色（无光熄灭 / 注册中 2Hz 闪 / O5 常亮） |
| 光信号红灯 | gpio1.11 | `led-los` / `los` | `zte-pond` los 角色 |
| WPS | gpio0.6 | `led-wps` | 原生 LED 子系统 |

覆盖层脚本 `scripts/fix_g7615v2_lamps.py` 幂等执行：

1. 把上游误标成 `led-pon`/`pon` 的 gpio1.12 节点改名为 `led-net`/`net`；
2. 新增标准 `pwm-leds` `led-pon` 节点挂到 PWM 通道 3（period 1 000 000 ns，
   `PWM_POLARITY_INVERTED`——真机 `duty=period` 点亮，读回 inversed）；
3. 按本机 BOM 批次互换电源 / WLAN GPIO：电源 `gpio1.13→gpio1.6`、WLAN `gpio1.6→gpio1.13`，
   WLAN 节点保留 `phy0tpt` 原生触发；
4. 保留 WPS `gpio0.5 → gpio0.6`；
5. 使能 `CONFIG_LEDS_PWM=y`。

### 宽带灯按 WAN 拨号状态驱动（方案 A，`scripts/patch_pon_wan_net_led.py`）

原生 `zte-pond` 原本只看 PON 业务就绪标志决定 net 灯；本机 ONT 由本机 `pppoe-wan`
直接拨号，因此把 net 灯判据改为读本机 netifd 的 `network.interface.wan` 状态，三态：

| WAN 状态（`ubus call network.interface.wan status`） | net 灯 |
| --- | --- |
| `up=false`、`pending=false`（未拨号 / 掉线） | 熄灭（0） |
| `pending=true` 拨号中，或 `up=true` 还没拿到 IPv4 | 闪烁（1，250/250 ms） |
| `up=true` 且 `ipv4-address` 非空（拨号成功） | 常亮（2） |

- 仍是**同一个原生 `zte-pond` 守护进程**在查，复用它现有的 1 s LED 轮询节奏与既有
  LED 下发路径；**不新增第二个守护进程、不写 shell 轮询、不裸写 PWM**。
- 开关在 `/etc/config/pon`：`option net_led 'wan'`（本机）；`option net_led 'pon'`
  回到上游“按 PON 业务就绪”默认。代码内部默认 `pon`，上游默认行为不变。
- ubus 对象临时不可用 / 接口查不到时，保留上一次缓存状态，避免灯在瞬断时乱跳；
  首次启动缓存为空时按熄灭处理。
- 包依赖与链接仅加 `+libubox +libubus`，`zte-pond` 链接 `-lubox -lubus`。

### 面板按键（`scripts/patch_g7615v2_keys.py`）

真机实测两个实体键（active-low，空闲高、按下拉低；串口逐脚只读探针定位）：

| 面板键 | 全局 GPIO | gpiochip/line | linux,code | 派发脚本 |
| --- | --- | --- | --- | --- |
| WPS 键 | GPIO512 | gpio0 line0 | `KEY_WPS_BUTTON` | `/etc/rc.button/wps` → `/etc/rc.wps/*`（hostapd `wps_start`） |
| 无线开关 | GPIO542 | gpio1 line14 | `KEY_RFKILL` | 原生 `/etc/rc.button/rfkill` 翻转 WiFi 开/关 |

- 按键只注册为 gpio-keys 输入设备，动作走系统自带的 `rc.button` 热插拔链路，**不新增守护进程 / 轮询**。
- 无线开关用 `KEY_RFKILL` 直接命中固件原生的 `rfkill` 翻转脚本；上游 base-files 不带 `wlan` 动作脚本，`KEY_WLAN` 在本固件上没有对应处理器，故不采用。

### WLAN 灯出厂默认段（2G netdev，`scripts/patch_g7615v2_wlan_led.py`）

不改 DTS 原生触发，仿照 LAN1–4 把 WLAN 灯作为出厂默认段写进 `/etc/config/system`，刷机/恢复出厂后默认加载，Web 里可改可删：

| 项 | 值 |
| --- | --- |
| sysfs | `green:wlan` |
| trigger | `netdev` |
| dev | `phy0-ap0`（2.4G AP；一颗灯只绑一个 netdev，不写 5G） |
| mode | `link tx rx` |

- 走既有 `99-zte-leds-sync` 的 `add_netdev_led` 种子路径；该助手对已绑定 `green:wlan` 的段去重，不会覆盖 Web 已有的配置。
- 删掉这段后，开机回退到 DTS 的 `phy0tpt`；不新增守护进程 / 轮询。

本仓库**不**另加 shell 轮询守护进程，**不**裸写 `pwmchip0/pwm3`，**不**移除无线灯的
`phy0tpt` 原生触发。

## 上游评审结论（PR #583 已关闭）

| 改动 | 上游处理 | 未合入 / 合入原因 | 本仓库处理 |
| --- | --- | --- | --- |
| ZX279201 GPIO 方向位（`0x38` 高半字，`DIR_SHIFT=16`） | 已合入 `next`（`a42384d`） | 与 `zte,gpio-init`（`0x00ff00ff`）语义交叉印证，`zx279201.o` 零告警 | 直接继承，不重复打补丁 |
| DTS 新增 `led-fttr`（`<&zx279201 1 GPIO_ACTIVE_LOW>`） | 已合入 `next`（`a42384d`） | 与 `zte-fttrd` 原生 `green:fttr` 控制闭环 | 直接继承 |
| 7 个 shell 轮询服务（`zte-pon/wlan/internet-led` + `98-zte-status-led`） | 未合入 | 硬编码 `board_name`；1–3s 高频轮询 ubus；与原生 `zte-pond` / `phy0tpt` 冲突；绕过 `leds-pwm` 裸写 `pwmchip0/pwm3` | 不保留、不再提交同类脚本 |
| 电源 / 无线 `gpio1.6` ↔ `gpio1.13` 对调并删除 `phy0tpt` | 未合入 | 存在 `#86` 与 `#180/#414` 批次 BOM 分歧，单向翻转会破坏 `#86` 批次；且会移除内核原生无线触发 | 本固件按本机批次对调电源/WLAN GPIO（power=1.6、wlan=1.13），但**保留** `phy0tpt`；此对调不进上游 PR |
| `led-pon` 改名 `led-internet` | 未合入 | 当前 DTS 未定义 `pwm-leds` 的 `:pon` 节点，改名会使 `zte-pond` 失去 PON 灯原生接管 | 验证固件：先新增 `pwm-leds` `:pon`（pwm3），再把 gpio1.12 改 `:net` |

> 合规方向：用标准 `pwm-leds` 定义 `:pon` 节点交给 `zte-pond` 原生接管，而不是 shell 守护脚本裸写
> PWM 通道——本仓库验证固件即按此落地；待上游 `next` 合入后，本覆盖层可整体回退为只留 WPS。

> ⚠️ **BOM 注意**：上游存在两批硬件，电源 / WLAN 互换方向、WPS GPIO（gpio0.5 vs gpio0.6）
> 都可能不同。本固件只适合 **本机这一批**：power=gpio1.6、wlan=gpio1.13、wps=gpio0.6。
> 刷机后若某颗灯失控，说明是另一批 BOM，不要在本仓库基础上继续叠加改动，应回退原厂灯位。

> ⚠️ **过渡说明**：上游 `next` 已合入 `led-fttr` 与 mfd 方向位；shell 轮询服务因红线未合入，本仓库不跟进。
> 电源/WLAN 对调与 WPS 增量是本机 BOM 专用，**不**进上游 PR；pwm-leds 光纤灯 + net 宽带灯映射待上游
> `next` 合入对应 DTS 后，把脚本里的 pon/net 叠加移除，只保留本机必要的 GPIO 增量。

## 配置拼装（对齐 Nattsu39/ZWRT-builder）

有效 `.config` 由工作流按以下顺序拼装：

```
configs/my.config          # 机型三行 + initramfs 救砖镜像
configs/common.config      # 防火墙4、fwupdate、ttyd、UPnP、WOL、zte-iptv/pon、flowproxy、诊断工具等基线
configs/wifi-mt76.config   # MT7916 开源 mt76 无线驱动（kmod-mt7915e / mt7916-firmware / wpad / caldata）
```

- `configs/common.config`、`configs/wifi-mt76.config`、`configs/kmod-exclusions.conf`
  以及 `scripts/prune-kmods.py`、`scripts/patch-upstream.py` 取自 Nattsu39/ZWRT-builder，
  保持与他站点发布的 `zwrt-zte_g7615v2-mt76-*.zip` 同一套包选择与裁剪规则。
- `luci-app-zte-pon`（LuCI PON 状态页与 `luci.zte-pon` ubus）与 `jsonfilter` 作为基线
  保留；本仓库不自带 LED 守护进程。
- 编译开启 `CONFIG_ALL_KMODS=y` 后，由 `prune-kmods.py` 按 `kmod-exclusions.conf`
  裁掉板型上不存在的硬件 kmod（声卡 / 视频 / CAN / 其他无线网卡 / 桌面 PCIe 网卡等）。
- 构建使用 `IGNORE_ERRORS=m`：内置（=y）与内核失败保持致命，仅放行零散的外置 =m kmod。

## 仓库结构

```
.
├── .github/workflows/build-zwrt.yml   # GitHub Actions 编译流水线
├── configs/
│   ├── my.config                      # 机型种子（三行 + initramfs）
│   ├── common.config                  # 编译加速与插件基线（取自 Nattsu39）
│   ├── wifi-mt76.config               # MT7916 开源 mt76 驱动（取自 Nattsu39）
│   └── kmod-exclusions.conf           # 无关硬件 kmod 裁剪规则（取自 Nattsu39）
├── scripts/
│   ├── fix_g7615v2_lamps.py            # DTS 三灯映射 + LEDS_PWM 配置（节点级定位 + 校验，可重复执行）
│   ├── patch_pon_wan_net_led.py        # net 灯改由 zte-pond 读 WAN 拨号状态三态驱动（方案 A）
│   ├── patch_g7615v2_keys.py           # 绑定 WPS 键 gpio0.0 / 无线开关 gpio1.14(KEY_RFKILL)，直连原生 rfkill 翻转
│   ├── patch_g7615v2_wlan_led.py       # 种子 WLAN 灯出厂默认段：netdev phy0-ap0(2G) link tx rx，LuCI 可改
│   ├── patch-upstream.py              # 上游兼容性补丁（取自 Nattsu39，幂等）
│   └── prune-kmods.py                 # 无关 kmod 裁剪（取自 Nattsu39）
└── README.md
```

## 工作流程

1. 检出本配置仓库；
2. 克隆 `fxfall/ZWRT@next`（可在 Dispatch 界面改分支 / SHA）；
3. 套用上游兼容补丁 + G7615V2 三灯映射补丁 + net 灯 WAN 状态源补丁；
4. feeds 更新安装、拼装 `.config`、`defconfig`、裁剪 kmod、`prereq`；
5. `make download` 后 `make IGNORE_ERRORS=m -j` 编译；
6. 把 `bin/targets/zte/zx279133/` 产物发布到本仓库 GitHub Release。

### Fork 镜像同步（`154038273/ZWRT`）

定时/手动编译且上游有变动时，工作流把上游 `next`、`master` 镜像强推到 fork
`154038273/ZWRT`（next/master 为纯上游镜像；fork 上的补丁分支
`g7615v2/pwm-pon-led` 不在推送范围内，不会被覆盖）。跨仓库推送用仓库 secret
`FORK_SYNC_TOKEN`（需 `repo` 写权限）；secret 缺失时该步仅告警跳过，不影响编译。

产物一般包含：

- `*-squashfs-sysupgrade.bin`：日常升级包（已在 ZWRT 上刷机过）；
- `*-initramfs.itb`：内存引导 / 救砖镜像（首次刷机或救砖用）；
- `*-rootfs.cpio.gz` 与 `*.manifest`、`buildinfo`。

## 固件更新检测（luci-app-fwupdate）

流水线产出的固件与 Release 兼容路由器里 `luci-app-fwupdate` 的更新检测：

- **版本号**：`CONFIG_VERSION_CODE=r<工作流运行号>-<上游短SHA>`，计数随每次构建递增，旧固件计数恒更小，可被判定为“有新版本”。
- **产物命名**：sysupgrade 镜像按 fwupdate 约定命名为 `...-sysupgrade-r<count>-<hash>.bin`，供检测正则匹配；资产 SHA-256 由 GitHub 在 `digest` 字段提供。
- **路由器侧配置**：LuCI「固件更新」页把 GitHub 仓库填为本仓库；若路由器直连 GitHub 不通，可在该页填下载镜像 `mirror` 或 HTTP `proxy`。NAS 看板另提供 `/api/fwupdate/latest`，返回与 GitHub `/releases/latest` 同形状的 JSON，可作为 `api_url` 指向。

## 使用步骤

1. 仓库 **Actions** 页选择 `Build ZWRT G7615V2 (LED fix)`，点 **Run workflow**；
2. 首次编译约 45–90 分钟，完成后在仓库 Releases 下载固件；
3. 刷机前备份原厂配置；sysupgrade 保留配置升级，救砖走 initramfs / TTL 流程。

## 上游参考

- 固件源码：<https://github.com/fxfall/ZWRT>
- 灯位问题：<https://github.com/fxfall/ZWRT/issues/414>
- 已关闭的灯位 + 服务评审 PR（历史参考）：<https://github.com/fxfall/ZWRT/pull/583>
- 对齐的云编译仓库：<https://github.com/Nattsu39/ZWRT-builder>
