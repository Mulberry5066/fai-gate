# 测试案例

七个案例（4 个工程包 + 3 个网表），覆盖健康基线、典型缺陷与边界场景。工程包案例都带 `req.json`（需求），
预期结论写在下面的表里 —— **表里的一行就是一条可复现的验收标准**。

```
python scripts/run_cases.py          # 一次跑完三个，打印预期 vs 实际
```

## 目录结构

以 `01_clean_555` 为例（`.eprj3` 是**文件夹**格式，不是单个大文件）：

```
cases/01_clean_555/
├── 01_clean_555.eprj3            # 工程索引
├── sch/
│   └── MainSheet/
│       └── SCH_1.esch2           # 原理图（JSON 记录流）
├── pcb/
│   └── PCB_1.epcb2               # PCB（JSON 记录流）
├── req.json                      # 需求：3.3V / 50mA，三条 must-have
└── req_missing_rail.json         # 反例需求：声明 5V_USB（设计里没有）→ C301 FAIL
```

> `01_clean_555` 同时带一份**反例需求**：`--req cases/01_clean_555/req_missing_rail.json` 会得到
> `BLOCK`、退出码 1，用于演示「需求说了要 5V，设计里却没有」是怎么被拦下的。
> 它也是 `tests/test_checks.py::test_missing_rail_blocks_the_gate` 的输入。

每个源文件是**一行一条记录**的 JSON 序列，信封格式：

```
{"type":"COMPONENT","ticket":1,"id":"c1"}||{"designator":"U1","name":"NE555","footprint":"SOIC-8" ...}|
```

`DOCHEAD` 记录划分文档段；`||` 与行尾 `|` 是分隔符。这样设计的好处：
**一行一条记录，git diff 可读，规则可正则可解析，CI 里不需要启动 EDA 客户端。**

## 案例总表

| 案例 | 用途 | 预期结论 | 预期退出码 | 命令 |
| --- | --- | --- | --- | --- |
| `01_clean_555` | 干净工程，验证「没有误报」 | `PASS` | 0 | `python -m fai check cases/01_clean_555 --req cases/01_clean_555/req.json` |
| `02_net_split` | 同一个 3.3V 网被写成 `VCC_3V3` 和 `VCC3V3` | `PASS_WITH_WARNINGS` | 0 | 同上，换目录 |
| `03_broken_batch` | 一次性注入 6 类缺陷 | `BLOCK` | 1 | 同上，换目录 |
| `04_defects_extra` | 四类隐性缺陷各一处（封装族错配 / 占位值 / 网名电压错 / 坐标重合） | `PASS_WITH_WARNINGS` | 0 | 同上，换目录 |
| `net_clean` | 健康网表（555 最小系统），验证网表判据不误报 | `PASS` | 0 | `python -m fai netlist cases/net_clean/net_clean.net` |
| `net_broken` | 位号重复 + 单引脚网络 + 电源轨没去耦 + 悬空器件 | `BLOCK` | 1 | `python -m fai netlist cases/net_broken/net_broken.net` |

> 环境要求：`PYTHONPATH=src`（或 `pip install -e .` 之后直接用 `fai`）。
> 报告默认写到 `<工程>/fai-report/`，含 `gate.json`、`GATE.md`、`GATE.html`。

## 01_clean_555 · 干净工程

**验证什么**：干净的板子不应该被拦下。这是误报率的基准 —— 一个只会报警的工具没有价值。

板书内容：NE555 定时器 + 10k 上拉 + 100nF 去耦，3.3V 供电，200×150 板框，4 个安装孔位（`H1`）。

| 判据 | 结果 | 说明 |
| --- | --- | --- |
| X001 | `PASS` | 3 个文件 / 15 条记录全部解析 |
| A101 A102 A103 | `PASS` | 器件都有封装与位号，两侧一致 |
| B201 B202 | `PASS` | 只有一张 3.3V 网，没有同义拆分 |
| C301 | `PASS` | 需求的 `3V3` 与设计的 `VCC_3V3` 归一后匹配 |
| D301 D302 D303 | `PASS` | 有安装孔、板框可解析、器件都在框内 |

## 02_net_split · 同义网名拆分

**验证什么**：这是 FAI 的核心判据 B201 —— 两个名字不同、实际同一张网。

注入：在 01 的基础上，原理图多一条 `NETLABEL: VCC3V3`，PCB 多一条 `NET: VCC3V3`。
于是工程里同时存在 `VCC_3V3` 和 `VCC3V3`。

| 判据 | 结果 | 说明 |
| --- | --- | --- |
| B201 | `WARN` | 「疑似同一张网：VCC3V3 与 VCC_3V3」，启发式，默认只告警 |
| B201（`--strict`） | `FAIL` | 加 `--strict` 后升级为不通过，结论变 `BLOCK`，退出码 1 |
| 其余 | `PASS` | 其他判据不受影响 |

**为什么它是告警而不是错误**：同名归一化是启发式的，存在"本来就该分开"的情况。
FAI 的选择是：**把判断摆出来，把决定权交给人（或 `--strict`），但不静默放过。**

## 03_broken_batch · 六类缺陷
**验证什么**：真正的烂板子要能被拦下，且每条都指得出来。

注入的六个缺陷（每个都对应一条判据）：

| # | 注入 | 应命中 | 结果 |
| --- | --- | --- | --- |
| 1 | 器件 `C1` 没有 `footprint` | A101 | `FAIL`，证据含 `C1` |
| 2 | 两个器件都叫 `R1` | A102 | `FAIL`，证据含重复位号 `R1` |
| 3 | 原理图没有 `FID`/安装孔，PCB 有 | A103 | `FAIL`，证据列出两侧各自缺的位号 |
| 4 | PCB 里 `NET: GND` 定义了两次 | B202 | `FAIL`，证据含 `GND×2` |
| 5 | 需求要 5V，设计里没有 5V 网 | C301 | `FAIL`，证据含 `5V` |
| 6 | `U2` 坐标 (300,300)，板框只有 200×150 | D303 | `FAIL`，证据含坐标与板框尺寸 |

外加一个：没有安装孔 → D301 `WARN`（启发式，不阻断）。

结论 `BLOCK`，6 项不通过 / 1 项告警 / 7 项通过，退出码 1。

## 04_defects_extra · 四类隐性缺陷

**验证什么**：这四类缺陷都不会让 DRC 报警，但会让人在贴片/上电时踩坑。一条一条都能被单独指出来。

| 判据 | 注入的缺陷 | 预期 |
| --- | --- | --- |
| `A104` | `R1`（电阻位号）配了 `C0603`（电容封装） | `WARN` |
| `A105` | `C1` 的值写成 `TBD` | `WARN` |
| `C302` | 需求只写了 3.3V，板子上却有一条 `VCC_5V`（需求未声明的电压） | `WARN` |
| `D304` | `C2`（130.05,100）与 `R1`（130,100）同层近重合 | `WARN` |

其余 10 条判据应全过。整体结论 `PASS_WITH_WARNINGS`、退出码 0；加 `--strict` 后升级为 `BLOCK`、退出码 1
（这四条都是启发式判据，默认只告警）。

## net_clean · 健康网表

这两个案例是 **KiCad 导出的网表**（`(export (components ...) (nets ...))`），不是工程包 ——
`fai netlist` 读的是**连接意图**，和 `fai check` 读设计文件是两个入口：

| 案例 | 注入的缺陷 | 对应判据 | 预期 |
| --- | --- | --- | --- |
| `net_clean` | 无 | — | 4 条全 `PASS`，退出码 0 |
| `net_broken` | `R1` 出现两次 | `N104` 位号重复 | `FAIL` |
| `net_broken` | `Net-(U2-Pad5)` 只有 1 个引脚 | `N101` 单引脚网络 | `WARN`（`--strict` → `FAIL`） |
| `net_broken` | `+5V` 上没有跨到 GND 的电容 | `N102` 电源轨缺去耦 | `WARN`（`--strict` → `FAIL`） |
| `net_broken` | `D1` 一个引脚都没接 | `N103` 悬空元件 | `WARN`（`--strict` → `FAIL`） |

为什么用 KiCad 网表而不是立创 EDA 自己的网表：它是跨 EDA 都能拿到的连接意图文本格式，
AD / Eagle / 立创都能导出或转成它；`fai netlist` 对非 KiCad 格式会**明确报错**，不猜。

## 这些案例的数据从哪来

- **全部是构造的 fixture**，按 `easyeda-eprj3-format` 文档的信封格式手写 —— 因为
  一份真实工程可能涉及他人的设计稿，不便直接放进测试集。
- 构造时**只使用公开格式规范**，不涉及任何厂商内部参数。
- 拿到真实工程时，正确的第一步是：
  ```
  python -m fai types <真实工程目录>
  ```
  先看记录类型与字段名是否与预期一致，再看覆盖率和判据结果 —— 不要指望第一次就全绿。
  README 第 11 节「诚实限制」里写清了这一点。

## 加新案例的约定

1. 建 `cases/NN_名称/`，放 `.eprj3` 索引 + `sch/` + `pcb/` + `req.json`；
2. 在 `cases/README.md` 的案例总表加一行，写明预期结论与退出码；
3. 在 `tests/test_checks.py` 的 `EXPECTED` / `EXPECTED_VERDICT` / `EXPECTED_EXIT` 三张表里登记；
4. 在 `scripts/run_cases.py` 的 `CASES` 里登记；
5. 跑 `python scripts/run_cases.py` 与 `python -m unittest`，两边都必须绿。

**预期结果一旦写进 README 就是对评审的承诺**，改判据逻辑时必须同步改预期表，不能只改代码。
