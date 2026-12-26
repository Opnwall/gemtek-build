# Gemtek XR1710G / XG2010G 定制固件自动编译

基于 [naoki66/ImmortalWrt-for-Gemtek-brightspeed](https://github.com/naoki66/ImmortalWrt-for-Gemtek-brightspeed) 的 GitHub Actions 自动编译仓库，**本仓库不存放主仓源码，只保存设备配置、定制包、菜单脚本与工作流；每次编译由 Actions 现拉上游源码并自动构建、校验、发布**。

## 设备与镜像

| 设备 | profile | 种子配置 | 引导方案 |
| --- | --- | --- | --- |
| Gemtek XR1710G | `gemtek_xr1710g` | `configs/xr1710g.config` | 原厂 U-Boot + chainloader（**切勿刷写 UBI 布局**） |
| Gemtek XG2010G | `gemtek_xg2010g-ubi` | `configs/xg2010g.config` | `naoki66/uboot-an758x`（UBI 布局） |

两款设备同为 Airoha AN7581，但分区布局与设备树不兼容，固件不可互刷。

## 定制内容

- **默认主题**：每次编译自动拉取 [huladabang/luci-theme-maofan](https://github.com/huladabang/luci-theme-maofan) 最新 Release（`luci-app-maofan` / `luci-theme-maofan` / `maofan-data` / `maofan-stun`），LuCI 默认进入猫饭主题，其余主题不保留。
- **集成插件**：EasyTier 2.7.2（官方 aarch64 二进制）、ACME 证书（含 DNS-01 与中文语言包）、DDNS、UPnP；HomeProxy（sing-box）仅 XR1710G 启用。
- **移除插件**：终端（ttyd）、全能推送（pushbot / 微信推送）、OpenClash / Honk、系统 → 插件、IPTV 转发、策略路由（pbr）、watchcat、网络唤醒、定时唤醒、ZeroTier、指定网关、AC 控制器代理（ac-agent）等。
- **默认设置**：管理地址 `192.168.1.1`（preinit 与 uci-defaults 双保险），`root` 密码为空。

## 目录结构

```
.
├── .github/workflows/build.yml          # 双机型 matrix 自动编译工作流
├── configs/                             # xr1710g.config / xg2010g.config
├── files/etc/uci-defaults/              # 首次启动默认地址/主题/空密码
├── package/custom/luci-app-easytier/    # EasyTier 2.7.2 LuCI 包（二进制由 CI 下载）
└── scripts/
    ├── install_maofan_release.py        # 拉取猫饭最新 Release 并解包为源码包
    ├── install_easytier.py              # 下载官方 2.7.2 aarch64 二进制并覆盖 feed
    ├── menu.py                          # 菜单裁剪 + 字数升序排序
    ├── customize.py                     # 主题/配置/默认项/菜单统一处理
    └── verify.py                        # FIT 镜像、rootfs 与 manifest 校验
```

## 编译方式

1. **自动编译**：每日北京时间 00:00（UTC 16:00）自动同步上游最新代码并编译两台设备；推送配置/脚本到本仓库也会触发。
2. **手动编译**：Actions → `Build Gemtek Custom Firmware (XR1710G / XG2010G)` → `Run workflow`，可指定上游分支/提交、是否启用 ccache、是否发布 Release。
3. **产物**：每个机型的 zip 包含 `*.squashfs-sysupgrade.itb`、`.manifest`、`SHA256SUMS`、最终 `.config`、`menu-plan.json` 与 `verification.txt`。刷机前请执行 `sha256sum -c SHA256SUMS`。

## 刷机提醒

- XR1710G 仅支持「原厂 U-Boot 分区 + chainloader」布局，`gemtek_xr1710g-ubi` 镜像暂未完成（缺少 trueKey），不要刷写。
- XG2010G 首次从原厂刷入前必须通过串口确认启动状态并备份原厂 NAND/关键分区，保留 `bootloader`、`uenv`、`dsd` 与 `reserved_bmt`。
