#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清理上游源码树中与最新 feed 不兼容的历史补丁。

用法: python3 scripts/cleanup_stale_patches.py <源码根目录>

上游仓库的 patches/feeds/ 中部分补丁针对已变动的第三方 feed（如 argon、
smartdns）。这些包不在本定制固件的构建清单里，补丁失效会阻断编译，因此在
feeds update 之后、apply-feed-patches 之前剔除无法正向或反向应用的补丁。
"""
import pathlib
import subprocess
import sys


def main():
    src = pathlib.Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else pathlib.Path.cwd()
    base = src / "patches/feeds"
    if not base.is_dir():
        return
    stale = []
    for p in sorted(base.rglob("*.patch")):
        feed = p.relative_to(base).parts[0]
        fd = src / "feeds" / feed
        if not (fd / ".git").exists():
            continue
        data = p.read_bytes()
        fwd = subprocess.run(["git", "-C", str(fd), "apply", "--check", "-"],
                             input=data, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL).returncode == 0
        rev = subprocess.run(["git", "-C", str(fd), "apply", "--reverse", "--check", "-"],
                             input=data, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL).returncode == 0
        if not fwd and not rev:
            p.unlink()
            stale.append(p.relative_to(src).as_posix())
    print(f"已清理 {len(stale)} 个上游失效 feed 补丁:")
    for s in stale:
        print("  -", s)


if __name__ == "__main__":
    main()
