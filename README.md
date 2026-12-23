# ZWRT 云编译 · ZTE ZXHN G7615V2（电信版灯位修复）

基于上游 [fxfall/ZWRT](https://github.com/fxfall/ZWRT) `next` 分支，用 GitHub Actions
云端编译一份 G7615V2 固件，并按上游 issue [#414](https://github.com/fxfall/ZWRT/issues/414)
修复电信版面板灯位。

## 灯位修复内容

| 面板灯 | DTS 节点 | 修复前 GPIO | 修复后 GPIO |
| --- | --- | --- | --- |
| 电源 | `led_power` | gpio1.13 | **gpio1.6** |
| 无线 | `led-wlan` | gpio1.6 | **gpio1.13** |
| WPS | `led-wps` | gpio0.5 | **gpio0.6** |

三个灯均为 `GPIO_ACTIVE_LOW`（0 亮 / 1 灭）。WPS 保持 `default-state = "off"`，
启动后驱动 gpio0.6 为高电平，默认熄灭。

> ⚠️ **BOM 注意**：issue 评论里存在另一批硬件，WPS 仍接 gpio0.5 且工作正常。
> 本固件只适合 **WPS 接 gpio0.6 的电信版批次**。刷机后若 WPS 灯仍失控或无线/
> 电源灯反了，说明你是另一批 BOM，不要在本仓库基础上继续叠加改动，应回退原厂
> 灯位。

## 仓库结构

```
my-zwrt-build/
├── .github/workflows/build-zwrt.yml   # GitHub Actions 编译流水线
├── configs/
│   └── my.config                     # 目标机型 + 内置插件选项（按需取消注释）
├── scripts/
│   └── fix_g7615v2_leds.py           # 灯位补丁脚本（节点级定位 + 校验，可重复执行）
└── README.md
```

## 工作流程说明

1. 检出本配置仓库；
2. 克隆 `fxfall/ZWRT@next`（可在 Dispatch 界面改分支/SHA）；
3. 运行 `fix_g7615v2_leds.py` 改写 DTS 三处 GPIO，并做最终校验；
4. feeds 更新安装、`make defconfig`、`make download`、`make -j$(nproc)`；
5. 把 `bin/targets/zte/zx279133/` 下产物打包发布到本仓库 GitHub Release。

产物一般包含：
- `*-sysupgrade.bin`：日常升级包（已在 ZWRT 上刷机过）；
- `*-initramfs.itb`：内存引导 / 救砖镜像（首次刷机或救砖用）。

## 使用步骤

1. 把本目录内容推送到你自己的 GitHub 仓库（私有/公开均可；公开仓库 Actions 不限时）；
2. 仓库 **Actions** 页选择 `Build ZWRT G7615V2 (LED fix)`，点 **Run workflow**；
3. 首次编译约 45–90 分钟，完成后在仓库 Releases 下载固件；
4. 刷机前备份原厂配置；sysupgrade 保留配置升级，救砖走 initramfs/TTL 流程。

## 可调选项

`configs/my.config` 里注释了常用插件（SQM、IPTV、Prism、SMB、Docker、USB 网卡等），
取消对应注释后重新触发工作流即可。机型三行 `CONFIG_TARGET_*` 不要改动。

## 上游参考

- 固件源码：<https://github.com/fxfall/ZWRT>
- 灯位问题：<https://github.com/fxfall/ZWRT/issues/414>
- 云编译教程：<https://github.com/fxfall/ZWRT/issues/269>
