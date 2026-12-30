#!/usr/bin/env bash
# hx cbb resolve 检查: 真账本正例 + 菱形依赖/overrides 过期负例。
#
# 用法: ci/hx_cbb_check.sh <hx 二进制路径> [账本根目录, 默认脚本上级目录]
#
# 负例都在 mktemp 临时 fixture 里改副本, 不污染真账本:
#   - 菱形: fixture 中 cbb-edge-dcu 改为 requires cbb-foundation-codec@<2026.12,
#     与 BOM 钉版 ==2026.12 无单版本可同时满足, 必须硬阻断 (rc != 0)。
#   - 过期 override: fixture BOM 加 expires 2020-01-01 的 override,
#     以 --today 2026-12-29 求解必须红 (rc != 0)。
set -euo pipefail

HX=${1:?usage: hx_cbb_check.sh <hx-binary> [registry-root]}
ROOT=${2:-$(cd "$(dirname "$0")/.." && pwd)}
# 相对路径按调用方 cwd 解析, 转绝对路径后子命令不受 cd 影响
HX=$(cd "$(dirname "$HX")" && pwd)/$(basename "$HX")
ROOT=$(cd "$ROOT" && pwd)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

fail() { echo "hx_cbb_check: FAIL: $*" >&2; exit 1; }

# --- 正例: 真账本 bom-2026.12 必须解出全部七条组件 (多 CBB 依赖图:
# foundation-codec/domain-common 为根, components->foundation,
# infra->foundation+components, assembly->components+infra,
# dcu/iems->foundation+domain-common+components+infra+assembly),
# commit 与 BOM pin 一致 ---
"$HX" cbb resolve --registry "$ROOT" --bom 2026.12 >"$TMP/resolution.yaml" \
  || fail "real ledger resolve failed"
cat "$TMP/resolution.yaml"
for cbb in cbb-edge-dcu cbb-edge-iems cbb-foundation-codec cbb-domain-common cbb-edge-components cbb-edge-infra cbb-edge-assembly; do
  grep -q "cbb: $cbb" "$TMP/resolution.yaml" \
    || fail "resolution missing $cbb"
done
PIN=$(python3 - "$ROOT/boms/2026.12/bom.yaml" <<'PY'
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
print(re.search(r"commit: ([0-9a-f]{40})", text).group(1))
PY
)
COUNT=$(grep -c "commit: $PIN" "$TMP/resolution.yaml" || true)
[ "$COUNT" -eq 7 ] \
  || fail "expected all 7 components at BOM pin $PIN, found $COUNT"
echo "hx_cbb_check: real ledger resolve OK (7 CBBs: dcu+iems+foundation-codec+domain-common+components+infra+assembly @ $PIN)"

# --- 负例通用: 复制账本到临时 fixture, 打补丁后求解必须失败且报错含期望串 ---
expect_red() {
  local name=$1 fixture=$2 expect=$3; shift 3
  if "$HX" cbb resolve --registry "$fixture" --bom 2026.12 "$@" \
       >"$TMP/$name.out" 2>"$TMP/$name.err"; then
    cat "$TMP/$name.out" "$TMP/$name.err" >&2
    fail "$name: resolve unexpectedly succeeded"
  fi
  grep -q "$expect" "$TMP/$name.err" || {
    cat "$TMP/$name.err" >&2
    fail "$name: error missing expected '$expect'"
  }
  echo "hx_cbb_check: $name correctly blocked: $(cat "$TMP/$name.err")"
}

make_fixture() {
  local dest=$1
  mkdir -p "$dest"
  cp -r "$ROOT/registry" "$ROOT/boms" "$dest/"
}

# --- 候选 CBB 正例: stage9 五个 candidate (proto/wal/ota, pin PR head,
# 未合入不进 released BOM) 在 fixture BOM 中必须与 released 七条一起
# 解出 12 条依赖图 ---
make_fixture "$TMP/candidate"
python3 - "$TMP/candidate" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
bom = root / "boms/2026.12/bom.yaml"
text = bom.read_text(encoding="utf-8")
add = ""
for cid in ("cbb-dlt698-codec", "cbb-dlms-cosem-codec", "cbb-modbus-codec",
            "cbb-wal-ring-store", "cbb-ota-state-machine"):
    entry = (root / f"registry/shared/{cid}.yaml").read_text(encoding="utf-8")
    commit = re.search(r"commit: ([0-9a-f]{40})", entry).group(1)
    assert "status: candidate" in entry, cid
    add += (f"  - cbb: {cid}\n    version: \"2026.12-candidate\"\n"
            f"    commit: {commit}\n")
assert "overrides: []\n" in text
bom.write_text(text.replace("overrides: []\n", add + "overrides: []\n", 1),
               encoding="utf-8")
PY
"$HX" cbb resolve --registry "$TMP/candidate" --bom 2026.12 \
  >"$TMP/candidate-resolution.yaml" \
  || fail "candidate ledger resolve failed"
for cbb in cbb-dlt698-codec cbb-dlms-cosem-codec cbb-modbus-codec \
           cbb-wal-ring-store cbb-ota-state-machine; do
  grep -q "cbb: $cbb" "$TMP/candidate-resolution.yaml" \
    || fail "candidate resolution missing $cbb"
done
CAND_COUNT=$(grep -c "^- cbb: " "$TMP/candidate-resolution.yaml" || true)
[ "$CAND_COUNT" -eq 12 ] \
  || fail "expected 12 resolved entries (7 released + 5 candidate), found $CAND_COUNT"
echo "hx_cbb_check: candidate resolve OK (5 stage9 candidates + 7 released, entries=$CAND_COUNT)"

# 菱形依赖硬阻断
make_fixture "$TMP/diamond"
python3 - "$TMP/diamond/registry/linux/cbb-edge-dcu.yaml" <<'PY'
import sys
p = sys.argv[1]
text = open(p, encoding="utf-8").read()
old = "  - cbb-foundation-codec\n"
assert old in text, "requires line not found"
open(p, "w", encoding="utf-8").write(
    text.replace(old, "  - cbb-foundation-codec@<2026.12\n", 1))
PY
expect_red diamond "$TMP/diamond" "diamond conflict on cbb-foundation-codec"

# overrides 过期红
make_fixture "$TMP/expired"
python3 - "$TMP/expired/boms/2026.12/bom.yaml" <<'PY'
import sys
p = sys.argv[1]
text = open(p, encoding="utf-8").read()
old = "overrides: []\n"
assert old in text, "overrides line not found"
new = ("overrides:\n"
       "  - cbb: cbb-foundation-codec\n"
       "    reason: hx_cbb_check expired-override fixture\n"
       "    expires: \"2020-01-01\"\n"
       "    owner: ci\n")
open(p, "w", encoding="utf-8").write(text.replace(old, new, 1))
PY
expect_red expired-override "$TMP/expired" \
  "override for cbb-foundation-codec expired" --today 2026-12-29

echo "hx_cbb_check: OK (real resolve + diamond hard-block + expired override red)"
