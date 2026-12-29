# registry/linux

Linux 生态 CBB 登记面（kind: linux，格式按 `schemas/cbb.schema.json`）。
当前登记 5 条，均为粗粒度整层/产品线登记、不微仓化，源码留在 EdgeC、
本账本只钉 commit：

- `cbb-edge-dcu` — DCU 产品线（targets/dcu）
- `cbb-edge-iems` — IEMS 产品线（targets/iems）
- `cbb-edge-components` — components/ 共享组件闭包
- `cbb-edge-infra` — infra/ Linux 适配层
- `cbb-edge-assembly` — targets/common 共享装配层（组合根/产品骨架）

共享层条目（`cbb-foundation-codec`、`cbb-domain-common`）见 `../shared/`。
依赖边按 EdgeC product.yaml 装配闭包与各层 CMake 直接链接核定，
联合 BOM 与 compat-matrix 见 `../../boms/2026.12/`。
