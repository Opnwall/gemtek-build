#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""集成 EasyTier 2.7.2 官方 aarch64 二进制与 LuCI 定制包。

用法: python3 scripts/install_easytier.py <源码根目录>

- 从 EasyTier/EasyTier 的 v2.7.2 Release 下载官方 aarch64 二进制压缩包
- 将 easytier-core / easytier-cli / easytier-web-embed 写入定制包 files/
- 把仓库内的 package/custom/luci-app-easytier 覆盖进源码树
- 移除上游 feed 的同名 luci-app-easytier 链接，避免重复包定义
"""
import os
import pathlib
import shutil
import sys
import urllib.request
import zipfile

REPO = "Opnwall/gemtek-build"
EASYTIER_VERSION = "2.7.2"
ASSET = f"easytier-linux-aarch64-v{EASYTIER_VERSION}.zip"
URL = (f"https://github.com/EasyTier/EasyTier/releases/download/"
       f"v{EASYTIER_VERSION}/{ASSET}")
BINARIES = ("easytier-core", "easytier-cli", "easytier-web-embed")


def main():
    if len(sys.argv) < 2:
        sys.exit("用法: python3 install_easytier.py <源码根目录>")
    src = pathlib.Path(sys.argv[1]).resolve()
    repo = pathlib.Path(__file__).resolve().parents[1]
    local_pkg = repo / "package" / "custom" / "luci-app-easytier"
    version_mk = (local_pkg / "version.mk").read_text(encoding="utf-8")
    assert f"EASYTIER_VERSION={EASYTIER_VERSION}" in version_mk, "EasyTier 版本不一致"

    target_pkg = src / "package" / "custom" / "luci-app-easytier"
    shutil.rmtree(target_pkg, ignore_errors=True)
    shutil.copytree(local_pkg, target_pkg)

    files_dir = target_pkg / "easytier" / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    tmp_zip = pathlib.Path(os.environ.get("TMPDIR", "/tmp")) / ASSET
    print(f"===== 下载 EasyTier v{EASYTIER_VERSION} 官方 aarch64 二进制 =====")
    req = urllib.request.Request(URL, headers={"User-Agent": "gemtek-build"})
    with urllib.request.urlopen(req, timeout=180) as resp, tmp_zip.open("wb") as out:
        shutil.copyfileobj(resp, out)

    with zipfile.ZipFile(tmp_zip) as zf:
        names = zf.namelist()
        for name in BINARIES:
            matches = [n for n in names if pathlib.Path(n).name == name]
            if not matches:
                sys.exit(f"压缩包缺少 {name}: {names}")
            dest = files_dir / name
            with zf.open(matches[0]) as s, dest.open("wb") as d:
                shutil.copyfileobj(s, d)
            dest.chmod(0o755)
            print(f"  解包 {matches[0]} -> {dest.relative_to(src)} ({dest.stat().st_size} bytes)")
    tmp_zip.unlink(missing_ok=True)

    # 上游 easytier feed 同名 LuCI 包会与定制包冲突，移除其 install 链接
    feed_link = src / "package" / "feeds" / "easytier" / "luci-app-easytier"
    if feed_link.is_symlink() or feed_link.exists():
        feed_link.unlink()
        print(f"  移除冲突的上游 feed 链接: {feed_link.relative_to(src)}")


if __name__ == "__main__":
    main()
