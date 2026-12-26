#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Gemtek 定制固件配置与菜单处理。

用法: python3 scripts/customize.py <源码根目录> <xr1710g|xg2010g>

处理内容：
1. 将其它包对 bootstrap 主题的依赖替换为 maofan，默认主题指向 maofan（Bootstrap 主题包仍保留可切换）
2. 将 files/ 下的默认设置（192.168.1.1、空 root 密码、猫饭主题、中文语言）覆盖进源码树
3. 移除「系统 > 插件」等菜单，并按中文标题字数升序 + 指定相对位置/服务顺序重排四大菜单
4. 写入设备 .config，执行 make defconfig 与上游 set-build-version.sh
5. 校验主题、插件、EasyTier 版本与默认地址等关键配置
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import menu

DEVICES = {
    "xr1710g": "CONFIG_TARGET_airoha_an7581_DEVICE_gemtek_xr1710g=y",
    "xg2010g": "CONFIG_TARGET_airoha_an7581_DEVICE_gemtek_xg2010g-ubi=y",
}

REQUIRED = (
    "CONFIG_PACKAGE_luci-theme-maofan=y",
    "CONFIG_PACKAGE_luci-theme-bootstrap=y",
    "CONFIG_PACKAGE_luci-app-maofan=y",
    "CONFIG_PACKAGE_maofan-data=y",
    "CONFIG_PACKAGE_maofan-stun=y",
    "CONFIG_PACKAGE_easytier=y",
    "CONFIG_PACKAGE_luci-app-easytier=y",
    "CONFIG_EASYTIER_INCLUDE_WEBCONSOLE=y",
    "CONFIG_PACKAGE_luci-compat=y",
    "CONFIG_PACKAGE_luci-i18n-base-zh-cn=y",
    "CONFIG_PACKAGE_luci-app-acme=y",
    "CONFIG_PACKAGE_acme-acmesh=y",
    "CONFIG_PACKAGE_acme-common=y",
    "CONFIG_PACKAGE_acme-acmesh-dnsapi=y",
    "CONFIG_PACKAGE_luci-i18n-acme-zh-cn=y",
    "CONFIG_RUST_TOOLCHAIN_PREBUILT=y",
    "CONFIG_USE_RUST_TOOLCHAIN=y",
    "CONFIG_TARGET_DEFAULT_LAN_IP_FROM_PREINIT=y",
    'CONFIG_TARGET_PREINIT_IP="192.168.1.1"',
)

DEVICE_REQUIRED = {
    "xr1710g": (
        "CONFIG_PACKAGE_luci-app-homeproxy=y",
        "CONFIG_PACKAGE_sing-box=y",
    ),
    "xg2010g": (),
}

FORBIDDEN_PKGS = (
    "luci-app-ttyd", "ttyd",
    "luci-app-pushbot", "luci-i18n-pushbot-zh-cn", "luci-app-wechatpush",
    "luci-app-openclash", "luci-app-honk", "honk",
    "luci-app-naoki66-iptvserver", "luci-i18n-naoki66-iptvserver-zh-cn",
    "rtp2httpd", "igmpproxy", "omcproxy",
    "luci-app-pbr", "luci-i18n-pbr-zh-cn", "pbr",
    "luci-app-watchcat", "luci-i18n-watchcat-zh-cn", "watchcat",
    "luci-app-wol", "luci-i18n-wol-zh-cn", "etherwake",
    "luci-app-timewol", "luci-i18n-timewol-zh-cn",
    "luci-app-zerotier", "luci-i18n-zerotier-zh-cn", "zerotier",
    "luci-app-device-gateway",
    "ac-agent", "luci-app-ac-agent", "luci-i18n-ac-agent-zh-cn",
)


def patch_theme_dependencies(src):
    """将 feed Makefile 中对 bootstrap 的依赖替换为猫饭，默认主题指向猫饭。

    保留 luci-theme-bootstrap 包本身（configs 中显式启用，供用户在界面切换）。
    """
    patched = []
    for mf in sorted((src / "feeds").rglob("Makefile")):
        try:
            text = mf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "luci-theme-bootstrap" not in text:
            continue
        new = re.sub(r'\+luci-theme-bootstrap\b', "+luci-theme-maofan", text)
        if new != text:
            mf.write_text(new, encoding="utf-8")
            patched.append(mf.relative_to(src).as_posix())
    print(f"  已替换 {len(patched)} 处 bootstrap 主题依赖")
    for p in patched:
        print(f"    - {p}")

    luci_cfg = src / "feeds/luci/modules/luci-base/root/etc/config/luci"
    if luci_cfg.is_file():
        s = luci_cfg.read_text(encoding="utf-8")
        s = s.replace("option mediaurlbase '/luci-static/bootstrap'",
                      "option mediaurlbase '/luci-static/maofan'")
        luci_cfg.write_text(s, encoding="utf-8")
        print("  默认 mediaurlbase -> /luci-static/maofan")

    # luci-app-onu 默认依赖 omcproxy（IGMP/MLD 组播代理），本固件移除 IPTV 转发，
    # 按其 Makefile 注释从 LUCI_DEPENDS 中去掉该依赖
    onu_mk = src / "feeds/onu_config/luci-app-onu/Makefile"
    if onu_mk.is_file():
        s = onu_mk.read_text(encoding="utf-8")
        if "+omcproxy" in s:
            s = s.replace("+omcproxy ", "").replace(" +omcproxy", "")
            onu_mk.write_text(s, encoding="utf-8")
            print("  已移除 luci-app-onu 对 omcproxy 的依赖")


def patch_rust_pkg_depends(src):
    """为 onu_config 的 Rust 包补齐 libstd-rust 运行依赖。

    上游 airoha-pon-daemons / airoha-ponctl 的 DEPENDS 使用
    $(RUST_PKG_DEPENDS)，但在 feeds 元数据收集阶段该变量未能展开，
    导致 airoha-pond / ponctl 打包时报缺少 libstd-<ID>.so。
    显式补上 +libstd-rust，使动态链接的 Rust 二进制通过依赖校验。
    """
    patched = []
    for mf in sorted((src / "feeds" / "onu_config").glob("*/Makefile")):
        try:
            text = mf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "$(RUST_PKG_DEPENDS)" not in text or "+libstd-rust" in text:
            continue
        mf.write_text(
            text.replace("$(RUST_PKG_DEPENDS)", "$(RUST_PKG_DEPENDS) +libstd-rust"),
            encoding="utf-8",
        )
        patched.append(mf.relative_to(src).as_posix())
    print(f"  已为 {len(patched)} 个 Rust 包补齐 libstd-rust 运行依赖")
    for p in patched:
        print(f"    - {p}")


def patch_image_gzip_kernel(src):
    """将上游 an7581.mk 中已失效的 Build/gzip 换成 libdeflate-gzip。

    当前 buildroot 的 include/image-commands.mk 已移除 Build/gzip，但上游
    target/linux/airoha/image/an7581.mk 的 Device/gemtek_xg2010g-common 等
    仍使用 `KERNEL := kernel-bin | gzip`，导致 target/linux/install 报
    "Missing Build/gzip"。同文件其它设备已改用 libdeflate-gzip，其输出同为
    标准 gzip 流，与 FIT 中的 `-C gzip` 兼容。
    """
    mk = src / "target/linux/airoha/image/an7581.mk"
    if not mk.is_file():
        return
    text = mk.read_text(encoding="utf-8")
    old = "KERNEL := kernel-bin | gzip"
    new = "KERNEL := kernel-bin | libdeflate-gzip"
    count = text.count(old)
    if count:
        mk.write_text(text.replace(old, new), encoding="utf-8")
        print(f"  已将 an7581.mk 中 {count} 处 kernel-bin | gzip 替换为 libdeflate-gzip")


def patch_stale_rust_includes(src):
    """将已迁移到 buildroot 的 rust-package.mk 旧路径改为新路径。

    ImmortalWrt 已将 lang/rust 从 packages feed 移入源码根目录的
    include/rust-package.mk，但 onu_config 的部分 Rust 包仍引用旧路径，
    导致 make world 报 “No such file or directory”。
    """
    include_mk = src / "include/rust-package.mk"
    if not include_mk.is_file():
        print("  警告: include/rust-package.mk 不存在，跳过 Rust include 修复")
        return
    old = "$(TOPDIR)/feeds/packages/lang/rust/rust-package.mk"
    new = "$(INCLUDE_DIR)/rust-package.mk"
    patched = []
    for mf in sorted((src / "feeds").rglob("Makefile")):
        try:
            text = mf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        updated = text.replace(old, new)
        # rust/host 来自已移除的 packages/lang/rust，现由 CONFIG_USE_RUST_TOOLCHAIN 提供
        updated = updated.replace("PKG_BUILD_DEPENDS:=rust/host", "PKG_BUILD_DEPENDS:=")
        if updated == text:
            continue
        mf.write_text(updated, encoding="utf-8")
        patched.append(mf.relative_to(src).as_posix())
    print(f"  已修复 {len(patched)} 处 rust-package.mk / rust/host 引用")
    for p in patched:
        print(f"    - {p}")


def patch_rust_crates_fetch(src):
    """允许 onu_config 的 Rust 包从 crates.io 拉取 Cargo.lock 锁定的依赖。

    上游 include/rust-package.mk 默认给 cargo 传 --offline，但
    onu_config/airoha-pon-daemons 既没有 vendor tarball 也没有预置 crate 缓存，
    离线构建会报 “no matching package named `aes` found”。
    设置 PKG_SKIP_DOWNLOAD:=1 可去掉 --offline，同时保留 --locked 校验。
    """
    patched = []
    for mf in sorted((src / "feeds").rglob("Makefile")):
        try:
            text = mf.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "rust-package.mk" not in text or "PKG_SKIP_DOWNLOAD" in text:
            continue
        mf.write_text(text.rstrip() + "\n\nPKG_SKIP_DOWNLOAD:=1\n", encoding="utf-8")
        patched.append(mf.relative_to(src).as_posix())
    print(f"  已为 {len(patched)} 个 Rust 包启用 crates.io 依赖拉取")
    for p in patched:
        print(f"    - {p}")


def patch_rust_offline_flag(src):
    """移除上游 rust-package.mk 中固化的 cargo --offline 参数。

    airoha-pon-daemons 没有 vendor tarball，也没有预置 crates.io 缓存；
    RustBinPackage 宏在 Makefile 解析阶段就把 CARGO_PKG_ARGS 展开进
    Build/Compile recipe，后续再设置 PKG_SKIP_DOWNLOAD 已无法去掉 --offline。
    直接去掉 --offline，由 cargo 在线拉取 Cargo.lock 锁定的 crates，
    同时保留 --locked 保证版本一致。
    """
    mk = src / "include/rust-package.mk"
    if not mk.is_file():
        return
    text = mk.read_text(encoding="utf-8")
    old = "CARGO_PKG_ARGS = $(if $(PKG_SKIP_DOWNLOAD),,--offline)"
    if old in text:
        mk.write_text(text.replace(old, "CARGO_PKG_ARGS ="), encoding="utf-8")
        print("  已从 include/rust-package.mk 移除 cargo --offline 参数")


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in DEVICES:
        sys.exit("用法: python3 scripts/customize.py <源码根目录> <xr1710g|xg2010g>")
    src = pathlib.Path(sys.argv[1]).resolve()
    device = sys.argv[2]
    repo = pathlib.Path(__file__).resolve().parents[1]

    assert (src / "package/maofan/luci-theme-maofan/Makefile").is_file(), \
        "猫饭主题包缺失，请先执行 install_maofan_release.py"
    assert (src / "package/custom/luci-app-easytier/easytier/files/easytier-core").is_file(), \
        "EasyTier 二进制缺失，请先执行 install_easytier.py"

    print("===== [1] 移除其它主题依赖 =====")
    patch_theme_dependencies(src)

    print("===== [1b] 修复上游 Rust 包过期 include 路径与运行依赖 =====")
    patch_rust_pkg_depends(src)
    patch_stale_rust_includes(src)
    patch_image_gzip_kernel(src)
    patch_rust_crates_fetch(src)
    patch_rust_offline_flag(src)

    print("===== [2] 覆盖 files/ 默认设置 =====")
    shutil.copytree(repo / "files", src / "files", dirs_exist_ok=True)
    print("  已安装:", (repo / "files/etc/uci-defaults/99-zz-gemtek-custom").relative_to(repo))

    print("===== [3] 菜单裁剪与字数升序 + 指定顺序排序 =====")
    plan = menu.apply(src)
    second_level = plan["second_level"]
    paths = [x["path"] for x in second_level]
    assert not (set(plan["removed"]) & set(paths)), "待移除菜单仍存在"
    exempt = {r["moving"] for r in plan["relative_overrides"]} | set(plan["services_order"])
    for group in ("status", "system", "services", "network"):
        han = [x["han_count"] for x in second_level
               if x["path"].startswith(f"admin/{group}/") and x["path"] not in exempt]
        assert han == sorted(han), f"{group} 菜单未按字数升序"
    for r in plan["relative_overrides"]:
        group = r["moving"].split("/")[1]
        group_paths = [p for p in paths if p.startswith(f"admin/{group}/")]
        if r["moving"] in group_paths and r["anchor"] in group_paths:
            delta = 1 if r["after"] else -1
            assert group_paths.index(r["moving"]) - group_paths.index(r["anchor"]) == delta, \
                f"相对位置不符: {r['moving']} / {r['anchor']}"
    svc_paths = [p for p in paths if p.startswith("admin/services/")]
    expected_svc = [p for p in plan["services_order"] if p in svc_paths]
    assert svc_paths[:len(expected_svc)] == expected_svc, "服务菜单顺序不符"

    print("===== [4] 写入 .config 并执行 defconfig =====")
    seed = (repo / "configs" / f"{device}.config").read_text(encoding="utf-8")
    cfg = src / ".config"
    cfg.write_text(
        seed
        + "\nCONFIG_DEVEL=y\nCONFIG_CCACHE=y\n"
        + "CONFIG_RUST_TOOLCHAINOPTS=y\nCONFIG_RUST_TOOLCHAIN_PREBUILT=y\n",
        encoding="utf-8",
    )
    subprocess.run(["make", "-C", str(src), "defconfig"], check=True)

    # include/cargo-net.mk 将重试配置写到 dl/cargo，而 include/rust-values.mk
    # 将 CARGO_HOME 指向 staging_dir/hostpkg/cargo；同步一份以提升拉取稳定性
    cargo_cfg = src / "dl/cargo/config.toml"
    cargo_home_cfg = src / "staging_dir/hostpkg/cargo/config.toml"
    if cargo_cfg.is_file():
        cargo_home_cfg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cargo_cfg, cargo_home_cfg)

    env = os.environ.copy()
    env.setdefault("EXTRA_IMAGE_NAME", "maofan")
    subprocess.run(["bash", "scripts/set-build-version.sh", ".config"],
                   cwd=str(src), env=env, check=True)

    print("===== [5] 校验最终 .config =====")
    config = cfg.read_text(encoding="utf-8")
    lines = set(config.splitlines())
    assert DEVICES[device] in lines, f"设备 profile 未启用: {device}"
    for req in REQUIRED + DEVICE_REQUIRED[device]:
        assert req in lines, f"必需配置缺失: {req}"
    for p in FORBIDDEN_PKGS:
        assert f"CONFIG_PACKAGE_{p}=y" not in lines, f"已移除插件仍被启用: {p}"
    themes = [l for l in lines if re.match(r"^CONFIG_PACKAGE_luci-theme-.*=y$", l)]
    assert set(themes) <= {
        "CONFIG_PACKAGE_luci-theme-maofan=y",
        "CONFIG_PACKAGE_luci-theme-bootstrap=y",
    } and "CONFIG_PACKAGE_luci-theme-maofan=y" in themes, f"主题不符: {themes}"
    print("PASS: 设备 profile / 猫饭默认主题与 Bootstrap 保留 / EasyTier / 已移除插件 / 默认 192.168.1.1")


if __name__ == "__main__":
    main()
