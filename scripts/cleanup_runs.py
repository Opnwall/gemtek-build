#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只保留指定工作流最近的 N 次编译记录（同时清理其关联产物）。

用法: python3 scripts/cleanup_runs.py [--keep 3] [--repo OWNER/REPO] [--dry-run]

依赖已认证的 gh CLI（GH_TOKEN 或本机 gh auth）。
"""
import argparse
import json
import os
import re
import subprocess
import sys

WORKFLOW_FILE = "build.yml"


def default_workflow():
    """在 Actions 中从 GITHUB_WORKFLOW_REF 解析当前工作流文件名。"""
    ref = os.environ.get("GITHUB_WORKFLOW_REF", "")
    m = re.search(r"\.github/workflows/([^@/]+\.ya?ml)@", ref)
    return m.group(1) if m else WORKFLOW_FILE


def gh(*args, repo=None):
    cmd = ["gh", "api"]
    if repo:
        cmd += ["--repo", repo]
    cmd += list(args)
    return subprocess.check_output(cmd, text=True)


def gh_delete(path, repo=None, dry_run=False):
    if dry_run:
        print(f"  [dry-run] DELETE {path}")
        return
    subprocess.run(["gh", "api", "-X", "DELETE", path, "--repo", repo],
                   check=True, stdout=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=int, default=3, help="保留最近几次编译（默认 3）")
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"))
    ap.add_argument("--workflow", default=None,
                    help="只清理指定工作流文件（默认当前工作流或 build.yml）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.keep < 1:
        sys.exit("--keep 必须 >= 1")
    if not args.repo:
        sys.exit("请通过 --repo 或 GITHUB_REPOSITORY 指定仓库")
    workflow = args.workflow or default_workflow()
    print(f"目标工作流: {workflow}")

    data = json.loads(gh(
        f"repos/{args.repo}/actions/workflows/{workflow}/runs?per_page=100"))
    runs = data.get("workflow_runs", [])
    old = runs[args.keep:]
    print(f"共 {len(runs)} 次编译，保留最近 {min(args.keep, len(runs))} 次，待清理 {len(old)} 次")

    for run in old:
        rid = run["id"]
        created = run.get("created_at", "")
        status = run.get("status", "")
        print(f"- 清理 run {rid} ({created}, {status})")
        try:
            arts = json.loads(gh(f"repos/{args.repo}/actions/runs/{rid}/artifacts")) \
                .get("artifacts", [])
            for art in arts:
                gh_delete(f"repos/{args.repo}/actions/artifacts/{art['id']}",
                          args.repo, args.dry_run)
        except subprocess.CalledProcessError as e:
            print(f"  警告：列取 run {rid} 的产物失败: {e}", file=sys.stderr)
        gh_delete(f"repos/{args.repo}/actions/runs/{rid}", args.repo, args.dry_run)


if __name__ == "__main__":
    main()
