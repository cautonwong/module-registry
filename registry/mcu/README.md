# registry/mcu（占位）

MCU 生态 CBB 登记面。modular-001 已冻结，冻结期不在此登记新条目；
解冻或新 MCU 仓接入时，按 `schemas/cbb.schema.json` 在此目录加
`cbb-<name>.yaml`（kind: mcu），并在当期 BOM 的 compat-matrix 中声明
对应 target。
