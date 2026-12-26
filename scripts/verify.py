#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验最终 FIT 镜像内容。

用法: python3 scripts/verify.py <源码根目录> <xr1710g|xg2010g>
"""
import hashlib
import json
import pathlib
import re
import subprocess
import sys

COMPAT = {
    "xr1710g": "gemtek,xr1710g",
    "xg2010g": "gemtek,xg2010g-ubi",
}
PROFILE = {
    "xr1710g": "gemtek_xr1710g",
    "xg2010g": "gemtek_xg2010g-ubi",
}
MAOFAN_ASSETS = (
    ("www/luci-static/resources/maofan/dashboard.js",
     "luci-app-maofan/root/www/luci-static/resources/maofan/dashboard.js"),
    ("www/luci-static/resources/maofan/overlays.js",
     "luci-app-maofan/root/www/luci-static/resources/maofan/overlays.js"),
    ("usr/share/maofan/snapshot.uc",
     "maofan-data/root/usr/share/maofan/snapshot.uc"),
    ("www/luci-static/maofan/cascade.css",
     "luci-theme-maofan/root/www/luci-static/maofan/cascade.css"),
    ("www/luci-static/resources/menu-maofan.js",
     "luci-theme-maofan/root/www/luci-static/resources/menu-maofan.js"),
)
FORBIDDEN = (
    "airoha-pon-debug", "asterisk", "naoki66-proxy-preserve",
    "luci-app-ttyd", "ttyd", "luci-app-pushbot", "luci-app-wechatpush",
    "luci-app-openclash", "luci-app-honk", "honk",
    "luci-app-naoki66-iptvserver", "rtp2httpd", "igmpproxy", "omcproxy",
    "luci-app-pbr", "pbr", "luci-app-watchcat", "watchcat",
    "luci-app-wol", "etherwake", "luci-app-timewol",
    "luci-app-zerotier", "zerotier", "luci-app-device-gateway",
    "ac-agent", "luci-app-ac-agent",
)


def prop(image, node, key):
    return int(subprocess.check_output(
        ["fdtget", "-t", "x", str(image), node, key], text=True).strip(), 16)


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in COMPAT:
        sys.exit("用法: python3 scripts/verify.py <源码根目录> <xr1710g|xg2010g>")
    src = pathlib.Path(sys.argv[1]).resolve()
    device = sys.argv[2]
    outdir = src.parent / f"verify-{device}"
    outdir.mkdir(exist_ok=True)

    target_dir = src / "bin/targets/airoha/an7581"
    images = sorted(target_dir.glob(f"*{PROFILE[device]}*-squashfs-sysupgrade.itb"))
    assert images, f"未找到镜像: {PROFILE[device]}"
    image = images[0]
    print(f"镜像: {image.name} ({image.stat().st_size} bytes)")

    with image.open("rb") as fh:
        for name, out in (("rootfs-1", "verified-rootfs.squashfs"),
                          ("fdt-1", "verified-device.dtb")):
            node = "/images/" + name
            fh.seek(prop(image, node, "data-position"))
            (outdir / out).write_bytes(fh.read(prop(image, node, "data-size")))

    compat = subprocess.check_output(
        ["fdtget", str(outdir / "verified-device.dtb"), "/", "compatible"],
        text=True).strip()
    assert COMPAT[device] in compat, f"DTB compatible 不匹配: {compat}"

    r = outdir / "verified-rootfs"
    subprocess.run([str(src / "staging_dir/host/bin/unsquashfs4"), "-f", "-d", str(r),
                    str(outdir / "verified-rootfs.squashfs")],
                   check=True, stdout=subprocess.DEVNULL)

    # root 密码为空
    shadow = (r / "etc/shadow").read_text().splitlines()[0].split(":")
    assert shadow[0] == "root" and shadow[1] == "", "root 密码未留空"

    # 默认地址与默认主题
    custom = (r / "etc/uci-defaults/99-zz-gemtek-custom").read_text()
    assert "192.168.1.1" in custom and "/luci-static/maofan" in custom
    assert "/luci-static/maofan" in (r / "etc/config/luci").read_text()

    # 猫饭最新 Release 资源与原解包结果一致
    mf = src / "package/maofan"
    for pkg in ("luci-app-maofan", "luci-theme-maofan", "maofan-data", "maofan-stun"):
        assert (mf / pkg / "Makefile").is_file(), f"猫饭主题包缺失: {pkg}"
    for rel, from_pkg in MAOFAN_ASSETS:
        a = r / rel
        b = mf / from_pkg
        assert a.is_file() and b.is_file(), rel
        assert a.read_bytes() == b.read_bytes(), rel
        print(f"  猫饭资源 {rel}: {hashlib.sha256(a.read_bytes()).hexdigest()[:16]}")

    assert (r / "usr/bin/easytier-core").is_file()
    assert (r / "usr/bin/easytier-cli").is_file()
    assert (r / "usr/bin/easytier-web").is_file()
    assert (r / "usr/libexec/maofan-stun").is_file()

    # 软件包清单校验
    manifests = sorted(target_dir.glob(f"*{PROFILE[device]}*.manifest"))
    assert manifests, "缺少 manifest"
    manifest = manifests[0].read_text()
    assert re.search(r"^easytier - 2\.7\.2", manifest, re.M), "EasyTier 版本不是 2.7.2"
    assert re.search(r"^luci-app-easytier - 2\.7\.2", manifest, re.M), "EasyTier LuCI 版本不是 2.7.2"
    assert re.search(r"^luci-theme-maofan - ", manifest, re.M), "猫饭主题未安装"
    installed = {re.match(r"^([\w-]+) - ", l).group(1)
                 for l in manifest.splitlines() if re.match(r"^[\w-]+ - ", l)}
    assert "luci-app-acme" in installed and "acme-acmesh-dnsapi" in installed, "ACME 插件未安装"
    if device == "xr1710g":
        assert "luci-app-homeproxy" in installed and "sing-box" in installed, \
            "XR1710G 的 HomeProxy 插件未安装"
    else:
        assert "luci-app-homeproxy" not in installed and "sing-box" not in installed, \
            "XG2010G 不应包含 HomeProxy 插件"
    themes = re.findall(r"^(luci-theme-[\w-]+) - ", manifest, re.M)
    assert set(themes) <= {"luci-theme-maofan", "luci-theme-bootstrap"} \
        and "luci-theme-maofan" in themes, f"主题不符（应仅猫饭与 Bootstrap）: {themes}"
    leaked = sorted(set(FORBIDDEN) & installed)
    assert not leaked, f"已移除插件仍出现在镜像中: {leaked}"

    # 菜单排序与移除校验
    plan = json.loads((src / "menu-plan.json").read_text())
    second = plan["second_level"]
    paths = [x["path"] for x in second]
    exempt = {r["moving"] for r in plan.get("relative_overrides", [])} | \
        set(plan.get("services_order", []))
    for group in ("status", "system", "services", "network"):
        han = [x["han_count"] for x in second
               if x["path"].startswith(f"admin/{group}/") and x["path"] not in exempt]
        assert han == sorted(han), f"{group} 菜单未按字数升序"
    for r in plan.get("relative_overrides", []):
        group = r["moving"].split("/")[1]
        group_paths = [p for p in paths if p.startswith(f"admin/{group}/")]
        if r["moving"] in group_paths and r["anchor"] in group_paths:
            delta = 1 if r["after"] else -1
            assert group_paths.index(r["moving"]) - group_paths.index(r["anchor"]) == delta, \
                f"相对位置不符: {r['moving']} / {r['anchor']}"
    svc_paths = [p for p in paths if p.startswith("admin/services/")]
    expected_svc = [p for p in plan.get("services_order", []) if p in svc_paths]
    assert svc_paths[:len(expected_svc)] == expected_svc, f"服务菜单顺序不符: {svc_paths[:5]}"
    merged = {}
    for p in sorted((r / "usr/share/luci/menu.d").glob("*.json")):
        merged.update(json.loads(re.sub(r",(\s*[}\]])", r"\1", p.read_text())))
    for k in plan["removed"]:
        assert k not in merged, f"待移除菜单仍存在: {k}"
    for item in plan["second_level"]:
        spec = merged.get(item["path"])
        if isinstance(spec, dict) and "order" in spec:
            assert spec["order"] == item["order"], (item["path"], spec["order"], item["order"])
    print("PASS: 设备 DTB、空 root 密码、192.168.1.1、猫饭默认主题与 Bootstrap 保留、EasyTier 2.7.2、菜单字数升序及指定相对位置、已移除插件")


if __name__ == "__main__":
    main()
