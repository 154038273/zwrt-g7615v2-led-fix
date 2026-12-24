# ZWRT 云编译 · ZTE ZXHN G7615V2（电信版灯位修复）

基于上游 [fxfall/ZWRT](https://github.com/fxfall/ZWRT) `next` 分支，用 GitHub Actions
云端编译一份 G7615V2 固件。**插件基线与 [Nattsu39/ZWRT-builder](https://github.com/Nattsu39/ZWRT-builder)
保持一致**；本流水线相对上游 / Nattsu39 的改动分两类：按上游 issue
[#414](https://github.com/fxfall/ZWRT/issues/414) 修复电信版面板 GPIO 灯位，以及把光纤接入灯
做成固件内置、独占控制的 sysfs PWM 服务。

## 灯位修复内容

### GPIO 灯（均为 `GPIO_ACTIVE_LOW`，0 亮 / 1 灭）

| 面板灯 | DTS 节点 | 修复前 GPIO | 修复后 GPIO |
| --- | --- | --- | --- |
| 电源 | `led_power` | gpio1.13 | **gpio1.6** |
| 无线 | `led-wlan` | gpio1.6 | **gpio1.13** |
| WPS | `led-wps` | gpio0.5 | **gpio0.6** |

三个 GPIO 灯只改 IO 引脚，未加默认状态 / trigger 等多余动作。

### 光纤接入灯（固件内置脚本独占，不进 LED 子系统）

- 灯体位于 PWM 控制器 `pwm@14f10000` **通道 3**（引脚 p0-13，实测 sysfs 注入点亮；反相
  极性，占空比拉满点亮）。**不**在 DTS 里注册 `pwm-leds` 节点，**不**开启 `leds-pwm` 驱动，
  `/sys/class/leds/` 下不出现这颗灯，其他 trigger / 用户态都无法控制通道 3。
- 由打进 rootfs 的 procd 服务 `zte-pon-led` 轮询 `ubus call luci.zte-pon status_json`，按三态
  直接写 PWM sysfs：

| 判据 | 灯态 |
| --- | --- |
| `rx_los=1`（无光 / LOS） | 灭 |
| `rx_los=0` 且 `onu_state_num=5`（O5 Operation） | 常亮 |
| `rx_los=0` 且其他状态（O1–O4 / O6 / O7） | 1 Hz 闪烁（亮 0.5 s / 灭 0.5 s） |

- 服务文件随固件 rootfs 打包（`rootfs/usr/sbin/zte-pon-led` + `rootfs/etc/init.d/zte-pon-led`），
  并由 base-files 覆盖层内置 `S96zte-pon-led` / `K10zte-pon-led` rc.d 软链，默认启用，重刷 /
  恢复出厂不丢失。
- pinmux 保持上游原样；通道 1 是 CPU 调压 `regulator-cpu`（p0-8/p0-9 组），脚本与补丁都不引用、
  不复用它。

> ⚠️ **BOM 注意**：issue 评论里存在另一批硬件，WPS 仍接 gpio0.5 且工作正常。
> 本固件只适合 **WPS 接 gpio0.6 的电信版批次**。刷机后若 WPS 灯仍失控或无线/
> 电源灯反了，说明你是另一批 BOM，不要在本仓库基础上继续叠加改动，应回退原厂
> 灯位。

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
- `luci-app-zte-pon`（提供 `luci.zte-pon` ubus）与 `jsonfilter` 由光纤灯服务依赖，显式纳入基线。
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
├── rootfs/                             # 打进设备 base-files 的 rootfs 覆盖层
│   ├── etc/init.d/zte-pon-led         # procd 服务（START=96，respawn）
│   └── usr/sbin/zte-pon-led           # 光纤灯三态 PWM 控制脚本
├── scripts/
│   ├── fix_g7615v2_leds.py            # DTS GPIO 灯位补丁（节点级定位 + 校验，可重复执行）
│   ├── patch-upstream.py              # 上游兼容性补丁（取自 Nattsu39，幂等）
│   └── prune-kmods.py                 # 无关 kmod 裁剪（取自 Nattsu39）
└── README.md
```

## 工作流程

1. 检出本配置仓库；
2. 克隆 `fxfall/ZWRT@next`（可在 Dispatch 界面改分支 / SHA）；
3. 套用上游兼容补丁 + G7615V2 GPIO 灯位补丁；
4. 把 `rootfs/` 覆盖层拷入 `target/linux/zte/zx279133/base-files/`，建立 rc.d 软链；
5. feeds 更新安装、拼装 `.config`、`defconfig`、裁剪 kmod、`prereq`；
6. `make download` 后 `make IGNORE_ERRORS=m -j` 编译；
7. 把 `bin/targets/zte/zx279133/` 产物发布到本仓库 GitHub Release。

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
- 对齐的云编译仓库：<https://github.com/Nattsu39/ZWRT-builder>
