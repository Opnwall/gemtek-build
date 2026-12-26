#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据编译产物自动生成 GitHub Release 说明。

用法: python3 scripts/release_notes.py <artifacts-dir> <output-md>

<artifacts-dir> 为 publish job 下载的 firmware/ 目录，包含各机型的
GEMTEK-<device>-<run>.zip。版本、内核等数据全部取自编译产物，不使用硬编码。
"""
import datetime
import hashlib
import os
import pathlib
import re
import shutil
import sys
import tempfile
import zipfile

ORDER = ("xr1710g", "xg2010g")
MODEL_NAME = {"xr1710g": "Gemtek XR1710G", "xg2010g": "Gemtek XG2010G"}


def read_text(path, default=""):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return default


def parse_kv(text, key, quoted=True):
    pattern = rf'^{re.escape(key)}=("([^"]*)"|([^\s]*))' if quoted else rf'^{re.escape(key)}=([^\s]*)'
    m = re.search(pattern, text, re.M)
    if not m:
        return ""
    return (m.group(2) or m.group(3) or "") if quoted else (m.group(1) or "")


def parse_manifest(text, pkg):
    m = re.search(rf"^{re.escape(pkg)} - (\S+)", text, re.M)
    return m.group(1) if m else ""


def sha256_file(path):
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def collect(root):
    """从一个解压后的机型目录中提取全部版本信息。"""
    version_info = read_text(root / "version.buildinfo").strip().splitlines()
    firmware_version = next((l.strip() for l in version_info if l.strip()), "")
    config = read_text(root / "final.config")
    manifest = read_text(next(root.glob("*.manifest"), pathlib.Path()))
    verification = read_text(root / "verification.txt").strip().splitlines()
    source_commit = read_text(root / "source-version.txt").strip().splitlines()
    sums = read_text(root / "SHA256SUMS")
    images = sorted(root.glob("*.itb"))
    image = images[0] if images else None

    kernel = parse_kv(config, "CONFIG_LINUX") or parse_manifest(manifest, "kernel")
    dist = parse_kv(config, "CONFIG_VERSION_DIST") or "ImmortalWrt"
    ver_number = parse_kv(config, "CONFIG_VERSION_NUMBER") or "SNAPSHOT"
    target_board = parse_kv(config, "CONFIG_TARGET_BOARD")
    target_subtarget = parse_kv(config, "CONFIG_TARGET_SUBTARGET")
    target = f"{target_board}/{target_subtarget}" if target_board and target_subtarget else "airoha/an7581"

    if image:
        m = re.search(rf"^([0-9a-f]{{64}})\s+\*?{re.escape(image.name)}$", sums, re.M)
        image_sha = m.group(1) if m else sha256_file(image)
        image_name = image.name
        image_size = f"{image.stat().st_size / 1024 / 1024:.2f} MB"
    else:
        image_sha, image_name, image_size = "", "", ""

    return {
        "firmware_version": firmware_version or "未知",
        "kernel": kernel or "未知",
        "dist": dist,
        "ver_number": ver_number,
        "target": target,
        "maofan": parse_manifest(manifest, "luci-theme-maofan"),
        "easytier": parse_manifest(manifest, "easytier"),
        "homeproxy": parse_manifest(manifest, "luci-app-homeproxy"),
        "sing_box": parse_manifest(manifest, "sing-box"),
        "sftp": parse_manifest(manifest, "openssh-sftp-server"),
        "acme": parse_manifest(manifest, "luci-app-acme"),
        "source_commit": (source_commit[0].strip() if source_commit else ""),
        "verify": (verification[-1] if verification else ""),
        "image": image_name,
        "size": image_size,
        "sha256": image_sha,
    }


def main():
    if len(sys.argv) != 3:
        sys.exit("用法: python3 scripts/release_notes.py <artifacts-dir> <output-md>")
    artifacts = pathlib.Path(sys.argv[1]).resolve()
    output = pathlib.Path(sys.argv[2])
    zips = sorted(artifacts.glob("GEMTEK-*.zip"))
    if not zips:
        sys.exit(f"未找到固件压缩包: {artifacts}/GEMTEK-*.zip")

    records = {}
    with tempfile.TemporaryDirectory(prefix="gemtek-notes-") as tmp:
        for zp in zips:
            m = re.match(r"GEMTEK-(\w+)-", zp.name)
            device = m.group(1) if m else zp.stem.lower()
            dest = pathlib.Path(tmp) / device
            with zipfile.ZipFile(zp) as zf:
                zf.extractall(dest)
            folder = dest / MODEL_NAME.get(device, "")
            if not folder.is_dir():
                candidates = [p for p in dest.iterdir() if p.is_dir()]
                if len(candidates) != 1:
                    sys.exit(f"无法定位机型目录: {zp.name}")
                folder = candidates[0]
            records[device] = collect(folder)
            records[device]["zip"] = zp.name

    run_number = os.environ.get("GITHUB_RUN_NUMBER", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    commit = os.environ.get("GITHUB_SHA", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "Opnwall/Gemtek-Build")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    build_time = now.strftime("%Y-%m-%d %H:%M:%S +08:00")
    tag = os.environ.get("RELEASE_TAG") or (
        f"gemtek-{now.strftime('%Y%m%d')}-{run_number}" if run_number
        else f"gemtek-{now.strftime('%Y%m%d')}")
    title_devices = " / ".join(MODEL_NAME.get(d, d) for d in ORDER if d in records)

    lines = [
        f"## {title_devices} 定制固件",
        "",
        f"- 构建时间：{build_time}",
        f"- 定制构建版本：{tag}（构建号 #{run_number}，构建仓库 commit `{commit[:12]}`）" if commit
        else f"- 定制构建版本：{tag}",
    ]
    if run_id:
        lines.append(f"- 编译记录：[Actions Run #{run_number}]({server}/{repo}/actions/runs/{run_id})")
    lines += [
        "- 上游源码：`naoki66/ImmortalWrt-for-Gemtek-brightspeed`（编译时现拉，本仓库不含主仓源码）",
        "",
        "### 版本信息（取自编译产物）",
        "",
        "| 机型 | 固件版本（上游 REV） | 内核版本 | 系统版本 | 目标平台 |",
        "|---|---|---|---|---|",
    ]
    for device in ORDER:
        if device not in records:
            continue
        r = records[device]
        lines.append(
            f"| {MODEL_NAME.get(device, device)} | `{r['firmware_version']}` | `{r['kernel']}` | "
            f"{r['dist']} {r['ver_number']} | `{r['target']}` |"
        )

    lines += [
        "",
        "### 关键组件版本",
        "",
        "| 机型 | 猫饭主题 | EasyTier | ACME | HomeProxy / sing-box | SFTP |",
        "|---|---|---|---|---|---|",
    ]
    for device in ORDER:
        if device not in records:
            continue
        r = records[device]
        hp = f"{r['homeproxy']} / {r['sing_box']}" if r["homeproxy"] else "—"
        lines.append(
            f"| {MODEL_NAME.get(device, device)} | {r['maofan'] or '—'} | {r['easytier'] or '—'} | "
            f"{r['acme'] or '—'} | {hp} | {r['sftp'] or '—'} |"
        )

    lines += [
        "",
        "### 产物与校验",
        "",
        "| 机型 | 镜像文件 | 大小 | SHA256 | FIT 校验 |",
        "|---|---|---|---|---|",
    ]
    for device in ORDER:
        if device not in records:
            continue
        r = records[device]
        lines.append(
            f"| {MODEL_NAME.get(device, device)} | `{r['image']}` | {r['size']} | "
            f"`{r['sha256']}` | {r['verify'] or '见 verification.txt'} |"
        )

    src_commits = {r["source_commit"] for r in records.values() if r["source_commit"]}
    if src_commits:
        lines += ["", f"- 上游源码 commit：{', '.join(f'`{c}`' for c in sorted(src_commits))}"]
    lines += [
        "",
        "### 定制内容",
        "",
        "- 默认主题：猫饭最新 Release（默认启用），同时保留 Bootstrap 主题可供切换；已移除 naoki66 / argon 等其它主题",
        "- EasyTier：集成官方 v2.7.2 aarch64 二进制（easytier-core / easytier-cli / easytier-web）",
        "- ACME 证书：luci-app-acme + acme-acmesh-dnsapi + 中文语言包",
        "- SFTP：启用 openssh-sftp-server，FinalShell 等可直接浏览文件目录",
        "- HomeProxy（luci-app-homeproxy + sing-box + 中文语言包）：仅 XR1710G 启用",
        "- 已移除：终端(ttyd)、全能推送(pushbot/微信推送)、OpenClash/honk、系统>插件、IPTV 转发/语音/上网设置、PON 诊断、策略路由、watchcat、网络唤醒、定时唤醒、ZeroTier、指定网关、AC 控制器代理(ac-agent) 等，并清理残留配置",
        "- 状态/系统/服务/网络二级菜单按中文标题字数升序排列，并按设备要求固定 LED 配置、IP/MAC 绑定、服务组与 WiFi 计划的相对位置（详见各机型 menu-plan.json）",
        "- 默认管理地址 `192.168.1.1`，root 密码为空；已启用 SSH 与 SFTP",
        "- 每个压缩包含 SHA256SUMS、最终 .config、菜单排序清单、源码版本与 FIT 镜像校验结果",
        "",
        "⚠️ XR1710G 请使用原厂 U-Boot + chainloader 布局，切勿刷写 UBI 布局镜像；XG2010G 需配合 naoki66/uboot-an758x 引导。刷机前请阅读上游刷写说明并备份原厂分区。",
        "",
    ]

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines), encoding="utf-8")
    print(f"已生成 Release 说明: {output} ({len(lines)} 行, {len(records)} 个机型)")


if __name__ == "__main__":
    main()
