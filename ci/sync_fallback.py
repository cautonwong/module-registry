#!/usr/bin/env python3
"""hx 不可用时的最小 manifest sync 兜底 (west 形态)。

语义对齐 hx init/update 的最小子集:
  解析 manifest.yml -> 逐 project clone/fetch + checkout revision
  -> 写 hx.lock (YAML, 每 project 解析后的完整 commit), 等价锁定。

只支持: manifest.remotes[].url-base + projects[].{name,remote,url,revision,path}
revision 可为完整 commit / 分支 / tag; lock 里一律落完整 40 位 commit。
不支持 west 的 groups/import/submanifest (Phase 0 无此需求, 出现时切 hx)。

用法:
  sync_fallback.py --manifest examples/manifest.yml --workspace ./ws [--dry-run]
  sync_fallback.py --selftest   # 本地假仓正例, 不联网
依赖: pyyaml, git
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml


def parse_manifest(path):
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    manifest = (data or {}).get("manifest") or {}
    remotes = {r["name"]: r["url-base"].rstrip("/")
               for r in manifest.get("remotes") or []}
    projects = []
    for proj in manifest.get("projects") or []:
        url = proj.get("url")
        if not url:
            base = remotes.get(proj.get("remote"))
            if not base:
                raise ValueError(f"project {proj.get('name')}: no url and "
                                 f"unknown remote {proj.get('remote')!r}")
            url = f"{base}/{proj['name']}"
        projects.append({
            "name": proj["name"],
            "url": url,
            "revision": str(proj.get("revision") or "main"),
            "path": proj.get("path") or proj["name"],
        })
    if not projects:
        raise ValueError("manifest has no projects")
    return projects


def git(args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def sync(projects, workspace: Path, dry_run=False):
    locked = []
    for proj in projects:
        dest = workspace / proj["path"]
        print(f"{proj['name']}: {proj['url']} @ {proj['revision']} -> {dest}")
        if dry_run:
            locked.append({**proj, "commit": None})
            continue
        if (dest / ".git").exists():
            git(["fetch", "--tags", "origin"], cwd=dest)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            git(["clone", "--no-checkout", proj["url"], str(dest)])
        git(["checkout", "--detach", proj["revision"]], cwd=dest)
        commit = git(["rev-parse", "HEAD"], cwd=dest)
        locked.append({**proj, "commit": commit})
        print(f"  locked {commit}")
    if not dry_run:
        workspace.mkdir(parents=True, exist_ok=True)
        lock = {"lock-version": 1, "generated-by": "ci/sync_fallback.py",
                "projects": locked}
        (workspace / "hx.lock").write_text(
            yaml.safe_dump(lock, allow_unicode=True, sort_keys=False),
            encoding="utf-8")
        print(f"wrote {workspace / 'hx.lock'}")
    return locked


def selftest():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / "src-repo"
        src.mkdir()
        git(["init", "-q", "-b", "main", str(src)])
        git(["-C", str(src), "config", "user.email", "selftest@example.invalid"])
        git(["-C", str(src), "config", "user.name", "selftest"])
        (src / "f.txt").write_text("hello\n", encoding="utf-8")
        git(["-C", str(src), "add", "."])
        git(["-C", str(src), "commit", "-qm", "selftest"])
        head = git(["-C", str(src), "rev-parse", "HEAD"])
        manifest = tmp / "manifest.yml"
        manifest.write_text(yaml.safe_dump({"manifest": {"projects": [
            {"name": "src-repo", "url": str(src), "revision": head,
             "path": "src-repo"}]}}), encoding="utf-8")
        projects = parse_manifest(manifest)
        locked = sync(projects, tmp / "ws")
        assert locked[0]["commit"] == head, locked
        lock = yaml.safe_load((tmp / "ws" / "hx.lock").read_text(encoding="utf-8"))
        assert lock["projects"][0]["commit"] == head
        assert (tmp / "ws" / "src-repo" / "f.txt").read_text() == "hello\n"
        # 二次 sync (fetch 路径) 幂等
        assert sync(projects, tmp / "ws")[0]["commit"] == head
    print("sync_fallback selftest: PASS")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest")
    parser.add_argument("--workspace", default="./ws")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        return selftest()
    if not args.manifest:
        parser.error("--manifest required (or --selftest)")
    sync(parse_manifest(args.manifest), Path(args.workspace), args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
