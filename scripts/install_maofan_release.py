#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
按最新 GitHub Release 集成猫饭主题，替代仓库内本地源码与本地修订补丁。

用法: python3 scripts/install_maofan_release.py <TYFZA1 源码根目录>

从 huladabang/luci-theme-maofan 的 latest release 下载三个 all 架构 ipk
与 maofan-stun-linux-arm64，解包为 OpenWrt 标准源码包写入 <ROOT>/package/maofan/。
每次运行都会先清理旧的 package/maofan，保证始终与最新 release 一致。
"""
import io
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request

REPO = "huladabang/luci-theme-maofan"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
IPK_PREFIXES = ("luci-app-maofan_", "luci-theme-maofan_", "maofan-data_")
STUN_ASSET = "maofan-stun-linux-arm64"


def api_get_json(url):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "gemtek-build"})
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def download(url, path):
    # Release 资产为公开文件，不附 Authorization 头，避免重定向到对象存储时鉴权头冲突
    req = urllib.request.Request(url, headers={"User-Agent": "gemtek-build"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(path, "wb") as out:
        shutil.copyfileobj(resp, out)


def read_asset(outer, member):
    return outer.extractfile(member).read()


def parse_control(data):
    result = {}
    for line in data.decode("utf-8").splitlines():
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            result[k.strip()] = v.strip()
    return result


def split_version(ver):
    m = re.match(r"^([^-]+)(?:-r(\d+))?$", ver)
    return (m.group(1), m.group(2) or "1") if m else (ver, "1")


def make_depends(dep_str):
    parts = [p.strip() for p in dep_str.split(",") if p.strip()]
    return " ".join("+" + p for p in parts)


def write_makefile(pkg_dir, name, version, release, control, scripts, exec_paths):
    pkgver, pkgrel = split_version(version)
    title = control.get("Description", name).splitlines()[0].replace("$", "$$")
    depends = make_depends(control.get("Depends", ""))
    section = control.get("Section", "luci")
    category = "LuCI" if section == "luci" else section.capitalize()
    submenu = "3. Applications" if section == "luci" else ""

    lines = [
        "include $(TOPDIR)/rules.mk",
        f"PKG_NAME:={name}",
        f"PKG_VERSION:={pkgver}",
        f"PKG_RELEASE:={pkgrel}",
        f"PKG_LICENSE:={control.get('License', 'Apache-2.0')}",
        "PKGARCH:=all",
        "include $(INCLUDE_DIR)/package.mk",
        "",
        f"define Package/{name}",
        f"  SECTION:={section}",
        f"  CATEGORY:={category}",
    ]
    if submenu:
        lines.append(f"  SUBMENU:={submenu}")
    lines += [
        f"  TITLE:={title}",
    ]
    if depends:
        lines.append(f"  DEPENDS:={depends}")
    lines += [
        "endef",
        "",
        "define Build/Compile",
        "endef",
        "",
        f"define Package/{name}/install",
        "\t$(CP) ./root/. $(1)/",
    ]
    for p in exec_paths:
        lines.append(f"\tchmod 0755 $(1)/{p}")
    lines.append("endef")

    for key in ("conffiles", "postinst", "postrm", "prerm"):
        if key in scripts:
            lines += ["", f"define Package/{name}/{key}"]
            for line in scripts[key].rstrip("\n").splitlines():
                lines.append(line.replace("$", "$$"))
            lines.append("endef")

    lines += ["", f"$(eval $(call BuildPackage,{name}))", ""]
    with open(os.path.join(pkg_dir, "Makefile"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def install_ipk(ipk_path, out_root):
    with tarfile.open(ipk_path, "r:gz") as outer:
        ctrl_bytes = read_asset(outer, "./control.tar.gz")
        data_bytes = read_asset(outer, "./data.tar.gz")
    with tarfile.open(fileobj=io.BytesIO(ctrl_bytes), mode="r:gz") as ctrl_tar:
        control = parse_control(ctrl_tar.extractfile("./control").read())
        scripts = {}
        for m in ctrl_tar.getmembers():
            key = os.path.basename(m.name)
            if m.isfile() and key in ("conffiles", "postinst", "postrm", "prerm"):
                scripts[key] = ctrl_tar.extractfile(m).read().decode("utf-8")

    name = control["Package"]
    pkg_dir = os.path.join(out_root, name)
    root_dir = os.path.join(pkg_dir, "root")
    shutil.rmtree(pkg_dir, ignore_errors=True)
    os.makedirs(root_dir, exist_ok=True)

    exec_paths = []
    with tarfile.open(fileobj=io.BytesIO(data_bytes), mode="r:gz") as data_tar:
        for m in data_tar.getmembers():
            rel = m.name.lstrip("./")
            if not rel or rel == ".":
                continue
            dest = os.path.join(root_dir, rel)
            if m.isdir():
                os.makedirs(dest, exist_ok=True)
            elif m.isfile():
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                with data_tar.extractfile(m) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
                os.chmod(dest, m.mode & 0o777)
                if m.mode & 0o111:
                    exec_paths.append(rel)

    write_makefile(pkg_dir, name, control["Version"], control.get("Version", ""),
                   control, scripts, exec_paths)
    return name, control["Version"]


def install_stun(asset_path, out_root, tag):
    pkg_dir = os.path.join(out_root, "maofan-stun")
    files_dir = os.path.join(pkg_dir, "files")
    shutil.rmtree(pkg_dir, ignore_errors=True)
    os.makedirs(files_dir, exist_ok=True)
    shutil.copy2(asset_path, os.path.join(files_dir, "maofan-stun"))
    os.chmod(os.path.join(files_dir, "maofan-stun"), 0o755)
    version = tag.lstrip("v")
    makefile = f"""include $(TOPDIR)/rules.mk

PKG_NAME:=maofan-stun
PKG_VERSION:={version}
PKG_RELEASE:=1
PKG_LICENSE:=Apache-2.0

include $(INCLUDE_DIR)/package.mk

define Package/maofan-stun
  SECTION:=net
  CATEGORY:=Network
  TITLE:=MaoFan lightweight RFC 5780 STUN NAT probe
  URL:=https://github.com/{REPO}
endef

define Package/maofan-stun/description
  Lightweight standalone C RFC 5780 dual-socket STUN NAT classifier
  used by MaoFan OpenWrt dashboard (luci-app-maofan / maofan-data).
endef

define Build/Compile
endef

define Package/maofan-stun/install
\t$(INSTALL_DIR) $(1)/usr/libexec
\t$(INSTALL_BIN) ./files/maofan-stun $(1)/usr/libexec/maofan-stun
endef

$(eval $(call BuildPackage,maofan-stun))
"""
    with open(os.path.join(pkg_dir, "Makefile"), "w", encoding="utf-8") as f:
        f.write(makefile)
    return "maofan-stun", version


def main():
    if len(sys.argv) < 2:
        sys.exit("用法: python3 install_maofan_release.py <TYFZA1 源码根目录>")
    root = sys.argv[1]
    out_root = os.path.join(root, "package", "maofan")
    shutil.rmtree(out_root, ignore_errors=True)
    os.makedirs(out_root, exist_ok=True)

    release = api_get_json(API)
    tag = release["tag_name"]
    assets = {a["name"]: a["browser_download_url"] for a in release["assets"]}
    print(f"===== 猫饭主题最新 Release: {tag} ({release.get('published_at', '')}) =====")

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        for prefix in IPK_PREFIXES:
            matches = [n for n in assets if n.startswith(prefix) and n.endswith(".ipk")]
            if len(matches) != 1:
                sys.exit(f"未找到唯一的 {prefix}*.ipk，资产: {list(assets)}")
            name = matches[0]
            path = os.path.join(tmp, name)
            download(assets[name], path)
            pkg, ver = install_ipk(path, out_root)
            print(f"  解包 {pkg} ({ver}) <- {name}")

        if STUN_ASSET not in assets:
            sys.exit(f"未找到 {STUN_ASSET}")
        stun_path = os.path.join(tmp, STUN_ASSET)
        download(assets[STUN_ASSET], stun_path)
        pkg, ver = install_stun(stun_path, out_root, tag)
        print(f"  内置 {pkg} ({ver}) <- {STUN_ASSET}")

    for rel in ("www/luci-static/resources/maofan/dashboard.js",
                "www/luci-static/resources/maofan/overlays.js",
                "usr/share/maofan/snapshot.uc"):
        import hashlib
        p = os.path.join(out_root, "luci-app-maofan", "root", rel)
        if not os.path.exists(p):
            p = os.path.join(out_root, "maofan-data", "root", rel)
        if os.path.exists(p):
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            print(f"  {rel}: {h[:16]}...")


if __name__ == "__main__":
    main()
