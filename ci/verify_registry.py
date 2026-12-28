#!/usr/bin/env python3
"""module-registry 账本校验。

检查项:
  1. schema 校验: registry/**/*.yaml (cbb)、boms/**/bom.yaml (bom)、
     boms/**/compat-matrix.yaml 与 target 条目 (target 字段子集)
  2. 私有 URL 零泄漏: 全仓文本只允许白名单 https URL; SSH/git@/凭据形态一律红
  3. overrides 过期红: bom.overrides[].expires < today 即失败
  4. license 白名单: cbb.license 必须在 LICENSE_WHITELIST
  5. 交叉引用: bom.components 的 cbb 必须存在, 且 commit 命中该 cbb 的一条 release

用法: verify_registry.py [--root DIR] [--today YYYY-MM-DD] [--selftest]
依赖: pyyaml, jsonschema
"""
import argparse
import datetime
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker

LICENSE_WHITELIST = {
    "Apache-2.0", "MIT", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0",
}
# 只允许这些 https 前缀出现在账本里 (公开仓 + schema/许可证官方域)
ALLOWED_URL_PREFIXES = (
    "https://github.com/cautonwong/EdgeC",
    "https://github.com/cautonwong/module-registry",
    "https://github.com/cautonwong",  # url-base 形态, 仍须过下面的私有仓检查
    "https://json-schema.org/",
    "https://www.apache.org/licenses/",
    "http://www.apache.org/licenses/",
)
# 已知公开仓; github URL 指向此集合外的仓库视为潜在私有泄漏
PUBLIC_REPOS = {"cautonwong/EdgeC", "cautonwong/module-registry"}
URL_RE = re.compile(r"(?:https?|ssh|git)://[^\s\"'\)\]]+|git@[^\s\"'\)\]]+")
CREDENTIAL_RE = re.compile(
    r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|x-access-token:)"
)
TEXT_SUFFIXES = {".yaml", ".yml", ".json", ".md", ".py", ".txt", ""}


def load_yaml(path):
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def schema_errors(root, schema_name, data, label):
    schema = json.loads((root / "schemas" / schema_name).read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    return [f"{label}: schema: {e.message} (at {'/'.join(map(str, e.path)) or '.'})"
            for e in sorted(validator.iter_errors(data), key=lambda e: list(e.path))]


def scan_urls(root):
    errors = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path == root / "ci" / "verify_registry.py":
            continue  # 本文件含检测正则字面量, 不是账本数据
        if path.suffix not in TEXT_SUFFIXES and path.name != "LICENSE":
            continue
        text = path.read_text(encoding="utf-8", errors="strict")
        rel = path.relative_to(root)
        if CREDENTIAL_RE.search(text):
            errors.append(f"{rel}: credential-like string present (zero-leak rule)")
        for match in URL_RE.finditer(text):
            url = match.group(0).rstrip(".,;")
            if "\\" in url:
                continue  # schema 里的正则字面量, 不是实际 URL
            if url.startswith(("ssh://", "git://", "git@")):
                errors.append(f"{rel}: non-https/private-form URL leaked: {url}")
                continue
            gh = re.match(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", url)
            if gh and gh.group(1) not in PUBLIC_REPOS:
                errors.append(f"{rel}: github URL outside public allowlist: {url}")
                continue
            if not url.startswith(ALLOWED_URL_PREFIXES):
                errors.append(f"{rel}: URL outside allowlist: {url}")
    return errors


def verify(root: Path, today: datetime.date):
    errors = []
    root = root.resolve()

    # --- CBB 条目 ---
    cbbs = {}
    for path in sorted((root / "registry").rglob("*.yaml")):
        data = load_yaml(path)
        rel = path.relative_to(root)
        errors += schema_errors(root, "cbb.schema.json", data, str(rel))
        if not isinstance(data, dict):
            continue
        cid = data.get("id")
        if cid in cbbs:
            errors.append(f"{rel}: duplicate cbb id {cid}")
        cbbs[cid] = data
        if path.name != f"{cid}.yaml":
            errors.append(f"{rel}: filename must be {cid}.yaml")
        if data.get("license") not in LICENSE_WHITELIST:
            errors.append(f"{rel}: license {data.get('license')!r} not in whitelist "
                          f"{sorted(LICENSE_WHITELIST)}")
        for req in data.get("requires") or []:
            if req not in cbbs and not (root / "registry").rglob(f"{req}.yaml"):
                pass  # 前向引用在全部加载后统一查
    for cid, data in cbbs.items():
        for req in data.get("requires") or []:
            if req not in cbbs:
                errors.append(f"{cid}: requires unknown cbb {req}")

    # --- BOM ---
    for path in sorted((root / "boms").rglob("bom.yaml")):
        data = load_yaml(path)
        rel = path.relative_to(root)
        errors += schema_errors(root, "bom.schema.json", data, str(rel))
        if not isinstance(data, dict):
            continue
        for comp in data.get("components") or []:
            cbb = cbbs.get(comp.get("cbb"))
            if cbb is None:
                errors.append(f"{rel}: component references unknown cbb {comp.get('cbb')}")
                continue
            releases = {(r.get("version"), r.get("commit"))
                        for r in cbb.get("releases") or []}
            if (comp.get("version"), comp.get("commit")) not in releases:
                errors.append(f"{rel}: component {comp.get('cbb')} "
                              f"{comp.get('version')}@{comp.get('commit')} "
                              f"does not match any registered release")
        for override in data.get("overrides") or []:
            expires = override.get("expires")
            if isinstance(expires, datetime.date):
                exp = expires
            else:
                try:
                    exp = datetime.date.fromisoformat(str(expires))
                except ValueError:
                    errors.append(f"{rel}: override expires not a date: {expires!r}")
                    continue
            if exp < today:
                errors.append(f"{rel}: override for {override.get('cbb')} expired "
                              f"{exp.isoformat()} (< {today.isoformat()}), remove or renew")

    # --- compat-matrix: target 字段子集校验 ---
    for path in sorted((root / "boms").rglob("compat-matrix.yaml")):
        data = load_yaml(path)
        rel = path.relative_to(root)
        if not isinstance(data, dict) or not isinstance(data.get("targets"), list):
            errors.append(f"{rel}: compat-matrix must have targets list")
            continue
        for entry in data["targets"]:
            probe = {k: entry.get(k) for k in ("id", "kind", "arch", "status")}
            probe["id"] = entry.get("target")
            if entry.get("status") == "not-applicable":
                probe["status"] = "deprecated"  # schema 无此值, 矩阵层单独放行
            errors += schema_errors(root, "target.schema.json", probe,
                                    f"{rel}:{entry.get('target')}")
            for comp in entry.get("components") or []:
                if comp.get("cbb") not in cbbs:
                    errors.append(f"{rel}: compat component unknown cbb {comp.get('cbb')}")

    errors += scan_urls(root)
    return errors


def selftest(root: Path, today: datetime.date):
    """负例自测: 每种篡改都必须被 verify 抓红, 原样副本必须全绿。"""
    cases = []

    def mutate(name, fn, expect_substr):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "reg"
            shutil.copytree(root, copy, ignore=shutil.ignore_patterns(".git"))
            fn(copy)
            errs = verify(copy, today)
            ok = any(expect_substr in e for e in errs)
            cases.append((name, ok, errs))

    mutate("clean-copy-passes", lambda c: None, "\0never")  # 特殊处理见下
    cases[-1] = ("clean-copy-passes", cases[-1][2] == [], cases[-1][2])

    def expired_override(copy):
        p = copy / "boms/2026.12/bom.yaml"
        data = load_yaml(p)
        data["overrides"] = [{"cbb": "cbb-foundation-codec", "reason": "selftest",
                              "expires": "2020-01-01", "owner": "selftest"}]
        p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    mutate("expired-override-red", expired_override, "expired")

    def private_url(copy):
        p = copy / "registry/shared/cbb-foundation-codec.yaml"
        p.write_text(p.read_text(encoding="utf-8").replace(
            "https://github.com/cautonwong/EdgeC",
            "git@github.com:cautonwong/secret-private.git"), encoding="utf-8")
    mutate("private-url-red", private_url, "leaked")

    def bad_license(copy):
        p = copy / "registry/shared/cbb-foundation-codec.yaml"
        p.write_text(p.read_text(encoding="utf-8").replace(
            "license: Apache-2.0", "license: GPL-3.0-only"), encoding="utf-8")
    mutate("license-whitelist-red", bad_license, "not in whitelist")

    def short_commit(copy):
        p = copy / "registry/shared/cbb-foundation-codec.yaml"
        text = re.sub(r"commit: [0-9a-f]{40}", "commit: f43a915b",
                      p.read_text(encoding="utf-8"))
        p.write_text(text, encoding="utf-8")
    mutate("short-commit-schema-red", short_commit, "schema")

    def unknown_component(copy):
        p = copy / "boms/2026.12/bom.yaml"
        data = load_yaml(p)
        data["components"] = [{"cbb": "cbb-does-not-exist", "version": "1",
                               "commit": "0" * 40}]
        p.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    mutate("unknown-component-red", unknown_component, "unknown cbb")

    failed = [c for c in cases if not c[1]]
    for name, ok, errs in cases:
        print(f"selftest {name}: {'PASS' if ok else 'FAIL'}")
        if not ok:
            for e in errs:
                print(f"  {e}")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--today", default=None, help="YYYY-MM-DD, default: today")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    root = Path(args.root)
    today = (datetime.date.fromisoformat(args.today) if args.today
             else datetime.date.today())
    if args.selftest:
        return selftest(root, today)
    errors = verify(root, today)
    if errors:
        print(f"verify_registry: {len(errors)} error(s)")
        for e in errors:
            print(f"  ERROR {e}")
        return 1
    print("verify_registry: OK (schema / url-zero-leak / overrides / license / xrefs)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
