# module-registry

CBB（Common Building Block）账本 + 联合 BOM。本仓库**只存账本，不存业务源码**：
每条 CBB 记录指向源码所在的公开仓库、路径与钉死的 commit；联合 BOM 把某一期
各仓库的 commit 与 CBB 版本钉成一组可复现的组合。

modular-001 已冻结，不在本账本登记新条目；当前登记面为 EdgeC（Linux 生态）
与 shared 共享层，MCU 面为占位，待解冻/新仓接入时再登记。

## 布局

- `schemas/` — `cbb` / `bom` / `target` 三套 JSON Schema（draft 2020-12）
- `registry/shared/` — 跨生态共享 CBB（foundation codec、domain-common）
- `registry/linux/` — Linux 生态 CBB（dcu/iems 产品线 + components/infra/assembly 整层）
- `registry/mcu/` — MCU 生态 CBB（占位，modular-001 冻结期不登记）
- `boms/<yyyy.mm>/bom.yaml` — 联合 BOM：钉仓库 commit + CBB 版本 + 验证记录
- `boms/<yyyy.mm>/compat-matrix.yaml` — 该期 BOM 与 target 的兼容矩阵
- `ci/verify_registry.py` — 账本校验（schema / 私有 URL 零泄漏 / overrides 过期红 / license 白名单），`--selftest` 含负例
- `ci/hx_cbb_check.sh` — hx cbb resolve 检查：真账本正例 + 菱形依赖硬阻断 / overrides 过期负例（临时 fixture）
- `ci/sync_fallback.py` — hx 不可用时的最小 manifest sync 兜底（west 形态 manifest，产出 `hx.lock` 等价锁定文件）
- `examples/manifest.yml` — west/hx 形态 manifest 示例（module-registry + EdgeC）

## 规则

1. 只登记公开仓库的 https URL；私有 URL、SSH URL、凭据一律不进账本（CI 红）。
2. commit 必须写完整 40 位 hash，不写分支名/短 hash 作为钉版依据。
3. license 只收白名单（Apache-2.0 / MIT / BSD-2-Clause / BSD-3-Clause / ISC / MPL-2.0）。
4. BOM 里的 override 必须带 `expires` 日期，过期未清 CI 红。
5. BOM `status: candidate` 表示尚未完成发布级验证，不得当作已发布组合引用；
   `verification` 只写真实跑过的检查与结果，不写预期。

## 校验

```sh
pip install pyyaml jsonschema
python3 ci/verify_registry.py
python3 ci/verify_registry.py --selftest
```

## 同步（hx / 兜底）

首选 hx（west 形态：`hx init -m https://github.com/cautonwong/module-registry --mf examples/manifest.yml <ws>` 后在 ws 内 `hx sync` 按 manifest 拉取并写 `hx.lock`；`hx sync` / `hx build` / `hx cbb resolve` 已合入 eureka main bf83586b，CI 钉此版构建 hx 并对真账本跑 `hx cbb resolve --bom 2026.12`）。
hx 不可用时用兜底脚本，语义等价于 manifest 解析 + sync + 锁定：

```sh
python3 ci/sync_fallback.py --manifest examples/manifest.yml --workspace ./ws
# 产出 ws/hx.lock（每个 project 的解析后完整 commit）
python3 ci/sync_fallback.py --manifest examples/manifest.yml --workspace ./ws --dry-run
```

## License

Apache-2.0，见 `LICENSE`。
