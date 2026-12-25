# ZWRT 云编译 · ZTE ZXHN G7615V2（电信版 WPS 灯位补丁）

基于上游 [fxfall/ZWRT](https://github.com/fxfall/ZWRT) `next` 分支，用 GitHub Actions
云端编译一份 G7615V2 固件。**插件基线与 [Nattsu39/ZWRT-builder](https://github.com/Nattsu39/ZWRT-builder)
保持一致**。本仓库相对上游只保留一处灯位增量，其余面板灯位与运行时灯效全部跟随上游。

## 保留的灯位增量

### GPIO 灯（`GPIO_ACTIVE_LOW`，0 亮 / 1 灭）

| 面板灯 | DTS 节点 | 上游 GPIO | 本仓库 GPIO |
| --- | --- | --- | --- |
| WPS | `led-wps` | gpio0.5 | **gpio0.6** |

只替换 `led-wps` 的 `gpios` 行，节点里的 `color` / `function` / `default-state` /
`trigger` 等属性原样保留。其余灯位、默认状态、trigger 与运行时驱动全部沿用上游
`next`：电源 / 无线 / 宽带 / 光下联灯由上游 DTS 与原生 `zte-pond`、`netdev` / `phy0tpt`
等 trigger 驱动。本仓库**不**另加 shell 轮询守护进程，**不**改写 `led-pon` 节点名，
**不**移除无线灯的 `phy0tpt` 原生触发。

## 上游评审结论（PR #583 已关闭）

| 改动 | 上游处理 | 未合入 / 合入原因 | 本仓库处理 |
| --- | --- | --- | --- |
| ZX279201 GPIO 方向位（`0x38` 高半字，`DIR_SHIFT=16`） | 已合入 `next`（`a42384d`） | 与 `zte,gpio-init`（`0x00ff00ff`）语义交叉印证，`zx279201.o` 零告警 | 直接继承，不重复打补丁 |
| DTS 新增 `led-fttr`（`<&zx279201 1 GPIO_ACTIVE_LOW>`） | 已合入 `next`（`a42384d`） | 与 `zte-fttrd` 原生 `green:fttr` 控制闭环 | 直接继承 |
| 7 个 shell 轮询服务（`zte-pon/wlan/internet-led` + `98-zte-status-led`） | 未合入 | 硬编码 `board_name`；1–3s 高频轮询 ubus；与原生 `zte-pond` / `phy0tpt` 冲突；绕过 `leds-pwm` 裸写 `pwmchip0/pwm3` | 不保留、不再提交同类脚本 |
| 电源 / 无线 `gpio1.6` ↔ `gpio1.13` 对调并删除 `phy0tpt` | 未合入 | 存在 `#86` 与 `#180/#414` 批次 BOM 分歧，单向翻转会破坏 `#86` 批次；且会移除内核原生无线触发 | 不做对调，保留上游映射与 `phy0tpt` |
| `led-pon` 改名 `led-internet` | 未合入 | 当前 DTS 未定义 `pwm-leds` 的 `:pon` 节点，改名会使 `zte-pond` 失去 PON 灯原生接管 | 不改名，保留 `led-pon` |

> 合规方向（后续若要再向上游提）：若确认光纤接入灯固定接在 `pwm3`，应在 DTS 用标准
> `leds-pwm` 定义 `:pon` 节点，交给 `zte-pond` 原生接管，而不是用 shell 守护脚本裸写
> PWM 通道。

> ⚠️ **BOM 注意**：issue 评论里存在另一批硬件，WPS 仍接 gpio0.5 且工作正常。
> 本固件只适合 **WPS 接 gpio0.6 的电信版批次**。刷机后若 WPS 灯仍失控，说明你是另一批
> BOM，不要在本仓库基础上继续叠加改动，应回退原厂灯位。

> ⚠️ **过渡说明**：上游 `next` 已合入 `led-fttr` 与 mfd 方向位；电源 / 无线对调、
> `led-pon` 改名、shell 轮询服务因批次分歧或红线未合入，本仓库均不跟进。现有已刷固件
> 继续沿用此前打包的版本，等上游 `next` 有新的相关改动后再重新编译。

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
│   ├── fix_g7615v2_leds.py            # DTS WPS 灯位补丁（节点级定位 + 校验，可重复执行）
│   ├── patch-upstream.py              # 上游兼容性补丁（取自 Nattsu39，幂等）
│   └── prune-kmods.py                 # 无关 kmod 裁剪（取自 Nattsu39）
└── README.md
```

## 工作流程

1. 检出本配置仓库；
2. 克隆 `fxfall/ZWRT@next`（可在 Dispatch 界面改分支 / SHA）；
3. 套用上游兼容补丁 + G7615V2 WPS 灯位补丁；
4. feeds 更新安装、拼装 `.config`、`defconfig`、裁剪 kmod、`prereq`；
5. `make download` 后 `make IGNORE_ERRORS=m -j` 编译；
6. 把 `bin/targets/zte/zx279133/` 产物发布到本仓库 GitHub Release。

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
