# FAI · 过闸 —— 给 AI 画的板子一张带证据的验收单

[![CI](https://github.com/Mulberry5066/fai-gate/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Mulberry5066/fai-gate/actions/workflows/ci.yml)

> 一句中文需求进，一块板出，一纸验收单。
> **AI 画的板子，没人量过，不许下单。**

`#嘉立创EDA AI生态热身赛` · 工具生态赛道

## 30 秒上手（不用 clone）

```bash
pip install "fai @ git+https://github.com/Mulberry5066/fai-gate.git"
fai demo              # 两套内置夹具：干净工程 PASS、缺陷工程 BLOCK，各留一份 GATE.html
fai demo --open       # 同上，跑完顺手用浏览器打开报告
fai serve             # 网页版：把 .epro2 拖进去，出结论 + 证据，报告一键下载
```

零第三方依赖，只要 Python 3.10+；不想装也可以 `PYTHONPATH=src python -m fai demo` 直接跑源码。

---


## 1. 它解决什么问题

AI 现在能 30 秒画完一块板。问题不在画得慢，在于**没人验收**。

EDA 自带的 DRC 会告诉你「线宽不够」「间距不足」。它不会告诉你：

- 需求写的是 3.3V 供电，原理图里却是 `VCC_3V3` 和 `VCC3V3` 两个网 —— PCB 上两片铜皮互不相连，**上电不亮，DRC 全绿**；
- 原理图里三颗器件没有封装，转 PCB 时被静默丢弃 —— **板子上少了三个件**；
- 需求要 5V 输入，设计里压根没有 5V 这条网 —— **需求没实现，没人发现**；
- 器件坐标在板框外面 —— **板厂一刀裁掉**。

这些都是「结构上 DRC 抓不到」的缺陷。FAI 做的就是这个缺口：**把晶圆厂的首件检验（FAI, First Article Inspection）搬进 EDA**。
需求是图纸，AI 画的板是首件，没量过不许量产。

## 2. 它是什么 / 不是什么

| | 说明 |
| --- | --- |
| **是** | 一个命令行验收台：读 `.eprj3` → 跑确定性判据 → 出带证据的报告 + CI 退出码 |
| **是** | 一个可被别的 Agent 调用的判据层（`fai check --json` 输出结构化 `gate.json`） |
| **不是** | 又一个「AI 一句话画板」生成器 —— 那条路已经有人做了，且我们不解决信任问题 |
| **不是** | 改版 / diff 工具 —— 已有成熟作品 |
| **不是** | DRC 的替代品 —— 它查几何规则，FAI 查契约、一致性与需求符合性 |

### 与 easyeda-agent 的关系

同生态里最成熟的开源项目是 [easyeda-agent](https://github.com/zhoushoujianwork/easyeda-agent)（Go，MIT，1460★）：
它在编辑器里**动手画、动手改**，前提是编辑器开着、工程打开、允许外部交互。FAI 相反——**只要一个 `.eprj3` 文件夹，只读，判定**，因此能进 CI。

两者是上下游而不是竞品：它负责让 AI 画得动，FAI 负责让画出来的板**敢过闸**。

```bash
easyeda sch check && easyeda pcb check   # AI 在编辑器里画完、自查、显式保存
fai check MyBoard --req req.json --md GATE.md --strict   # 落到磁盘的工程进 CI 独立判定
```

它自己的文档写明了扩展 API 没有编程式 undo、阻抗所需的介质厚度读不全，所以「动手之后由独立判据复核」不是锦上添花，是必要环节。

**详细文档**：**[从哪开始](docs/从哪开始.md)** · [立项书](docs/立项书.md) · [目标验收表](docs/目标验收表.md) · [判据规格](docs/判据规格.md) · [真实格式笔记](docs/真实格式笔记.md) · [提交节奏](docs/提交节奏.md) · [参赛清单](docs/参赛清单.md) · [示例验收报告](docs/示例-验收报告.md) · [演示脚本](docs/演示脚本.md) · [真实工程实测](docs/真实工程实测.md) · [测试案例说明](cases/README.md)

## 3. 三条设计原则（评审可直接用来给这份作品打分）

1. **判据必须确定。** 每条判据是一个纯函数：同样的工程，永远同样的结论。LLM 只负责把中文需求翻译成条目，**不参与判定**。
2. **没数据不许过。** 任何因为字段缺失而无法判定的判据，返回 `UNKNOWN`（待复核），**绝不返回 `PASS`**。四档结论里，`UNKNOWN` 会让整份报告变成 `NEEDS_REVIEW`，退出码 2。
3. **每条结论必须带证据。** 报告里每个不通过项都指到位号、网名、文件与记录序号。证据被截断时会写明「另有 N 条未列出」。

## 4. 安装

零第三方依赖，只要 Python 3.10+。

```bash
# 方式 A：一条命令装成 `fai` 命令（推荐给只想看结果的人）
pip install "fai @ git+https://github.com/Mulberry5066/fai-gate.git"
fai demo                 # 两套内置夹具：干净工程通过 / 缺陷工程被拦

# 方式 B：从源码跑（给想改判据的人）
git clone https://github.com/Mulberry5066/fai-gate.git
cd fai
$env:PYTHONPATH="src"    # Windows PowerShell；macOS/Linux: export PYTHONPATH=src
python -m fai demo       # Windows 上若报 9009（`python` 是应用商店占位符），换成 py -3

# 方式 C：装成可编辑命令
pip install -e .
fai --version
```

`fai demo` 是给评审和第一次上手的人准备的：不下载任何工程包，跑完直接在 `./fai-demo/` 里留两份 `GATE.html`
（一份 `PASS`、一份 `BLOCK`），能看到「结论 + 每条判据的依据 + 证据行」长什么样。

## 5. 三分钟跑通

```bash
fai demo            # 两套内置夹具，约 1 秒
fai demo --open     # 跑完顺手用浏览器打开「缺陷合集」的报告

# 或者跑自己的工程（下面用仓库里的用例演示）
# 干净工程 —— 应该通过
python -m fai check cases/01_clean_555 --req cases/01_clean_555/req.json

# 同义网名拆分 —— 应该告警
python -m fai check cases/02_net_split --req cases/02_net_split/req.json

# 缺陷合集 —— 应该拦下
python -m fai check cases/03_broken_batch --req cases/03_broken_batch/req.json
```

需求可以直接写中文 —— 一句话就能出判定（内部拆成 `req.json`，只翻译不判决，拆不准会留 warning）：

```bash
python -m fai check cases/01_clean_555 --req-text "3.3V 单电源供电，最大 100mA。至少 1 个 M3 安装孔。"
python -m fai check cases/01_clean_555 --req-text "5V 电源轨，最大 1A。"   # BLOCK：C301 拦截

# 想存成需求文件给 CI 用：
python -m fai req --text "3.3V 单电源供电，容差 ±5%，最大 100mA。" --out case_req.json
```

工程包之外，还能直接读**网表**（连接意图）—— 悬空引脚、电源轨没去耦、位号重复这类问题只在网表里看得见：

```bash
# 健康网表 —— 4 条判据全过
python -m fai netlist cases/net_clean/net_clean.net

# 缺陷网表 —— 位号重复 + 单引脚网络 + 电源轨去掉耦 + 悬空器件，应 BLOCK（退出码 1）
python -m fai netlist cases/net_broken/net_broken.net
```

一次跑完三个案例并核对预期（CI 与演示视频用这个）：

```bash
python scripts/run_cases.py
```

单元测试：

```bash
python -m unittest discover -s tests -t .
```

报告输出到 `<工程>/fai-report/`：`gate.json`（机器读）、`GATE.md`（人读）、`GATE.html`（演示用）。

### 不想敲命令：`fai serve`（本地网页界面）

```bash
python -m fai serve          # 浏览器打开 http://127.0.0.1:8765/
```

把 `.epro2` / `.net` 拖进页面，或贴一个本机路径，点一下就能看到结论、每条判据的证据，以及三份报告的下载链接；也可以直接点页面上的「示例」挑案子。

左边是「投放 + 18 道闸 + 最近检查」：判据列表点开就能看到判定口径、出处、以及「为什么 DRC 抓不到」；每次检查都记进历史，点一条能把当次结果原样调回来（不重跑）。

![网页界面](docs/ui-home.png)

右边是结果：四档结论、四色计数、工程概况、需求对照表、按状态筛选的判据卡。第一条不通过项默认展开证据（位号、器件、位置、依据、DRC 差异）：

![验收单](docs/ui-result.png)

要贴进评审或周报时，点「导出汇报长图 PNG」，浏览器本地画一张 1400 宽的验收单（不依赖任何外部库、不上传服务器），直接拖进文档：

![汇报长图](docs/ui-long.png)

网页不是另写一套判断：它调用的仍然是 `run_all` + `build_gate`，所以同一份工程在网页、命令行、MCP 三处的结论与证据完全一致。服务只监听 `127.0.0.1`，工程文件不出本机。

给 Agent 用（MCP，stdio）：

```bash
python -m fai mcp        # 三个工具：check / rules / report
```

```
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"check","arguments":{"path":"cases/03_broken_batch","req":"cases/03_broken_batch/req.json"}}}
```

结论、证据、退出码与命令行完全同源 —— MCP 只是换了个入口。

## 6. 七个测试案例与预期结果

| 案例 | 注入了什么缺陷 | 预期结论 | 退出码 |
| --- | --- | --- | --- |
| `01_clean_555` | 无（健康基线：555 呼吸灯，3 器件 + 安装孔） | `PASS` | 0 |
| `02_net_split` | 同一个 3.3V 网被写成 `VCC_3V3` 与 `VCC3V3` 两个名字 | `PASS_WITH_WARNINGS`（B201 告警）<br>加 `--strict` 后 `BLOCK` | 0（`--strict` 时 1） |
| `03_broken_batch` | 器件缺封装 + 位号重复 + 只在 PCB 出现的器件 + 网名重复定义 + 缺 5V 电源轨 + 器件在板框外 + 无安装孔 | `BLOCK`（6 不通过 / 2 告警 / 6 通过） | 1 |
| `04_defects_extra` | 四类隐性缺陷各一处：`R1` 配了电容封装、`C1` 值是 `TBD`、网名 `VCC_5V` 供着 3.3V、`C2` 与 `R1` 坐标几乎重合 | `PASS_WITH_WARNINGS`（4 项告警） | 0 |

网表案例（`fai netlist`，只读连接关系）：

| 案例 | 注入了什么缺陷 | 预期结论 | 退出码 |
| --- | --- | --- | --- |
| `net_clean` | 无（555 最小系统的完整网表） | `PASS`（4 条全过） | 0 |
| `net_broken` | 位号 `R1` 重复 + `Net-(U2-Pad5)` 只连一个引脚 + `+5V` 上没有去耦电容 + `D1` 一个引脚都没接 | `BLOCK`（1 不通过 / 3 告警） | 1 |

完整逐条预期见 [`cases/README.md`](cases/README.md)。

案例集上的命中情况（这是能当场数的，不是编的）：`03` 注入 7 类缺陷 → **7/7 命中**（外加 1 条启发式告警 `D301`：没有安装孔）；`01` 是干净基线 → **0 误报**（14 条判据全过）；`04` 注入 4 类隐性缺陷 → **4/4 命中**。
想直接看输出长什么样（不用运行）：[`docs/示例-验收报告.md`](docs/示例-验收报告.md) —— 03 案例的完整报告原文。

## 7. 判据

当前 **18 条**，分六组（14 条读工程包，4 条读网表）：

| 组 | 管什么 | 现有判据 |
| --- | --- | --- |
| X | 工具自证（读了什么、漏了什么） | `X001` 工程可解析性 |
| A | 完整性：该有的有没有 | `A101` 封装缺失 · `A102` 位号缺失/重复 · `A103` 原理图与 PCB 位号不一致 · `A104` 位号前缀与封装族不匹配 · `A105` 器件值为空或占位符 |
| B | 一致性：两侧对不对得上 | `B201` 同义网名疑似拆分 · `B202` 网名重复定义 |
| C | 电气：能不能按需求工作 | `C301` 需求电源轨未实现 · `C302` 网名自称的电压与需求不符 |
| D | 可制造：做不做得出来 | `D301` 缺安装孔 · `D302` 板框缺失 · `D303` 器件在板框外 · `D304` 器件坐标重叠 |
| N | 网表：连接意图对不对（`fai netlist`） | `N101` 单引脚网络 · `N102` 电源轨缺去耦 · `N103` 悬空元件 · `N104` 位号重复 |

列出全部判据的定义、依据、以及「为什么 DRC 抓不到」：

```bash
python -m fai rules        # 终端可读
python -m fai rules --md   # markdown 表格，可直接贴进评审文档
python -m fai rules --brief  # 每条判据一行，录屏/速查用
```

判据规格（含误报风险与数据依赖）见 [`docs/判据规格.md`](docs/判据规格.md)。

## 8. 与 DRC 的边界（这段是重点）

嘉立创EDA 已经内置了加工能力规则模板（工程里能看到 `JLCPCB Capability(High Frequency Board)` 这类规则模板），DRC 把**几何规则**做得很好。FAI 刻意不重复它，只做结构上 DRC 做不到的四类：

| 类别 | 为什么 DRC 做不到 | FAI 的做法 |
| --- | --- | --- |
| 跨域一致性 | DRC 在单板内运行，看不到原理图、BOM、需求 | 同时读 `.esch2` 与 `.epcb2`，比对位号与网名 |
| 需求符合性 | DRC 不知道「需求」是什么，只校验网表内部自洽 | 需求条目 → 判据 → 证据，单向追溯 |
| 语义性缺陷 | 两个名字不同的网在物理上就是两个网，几何完全合法 | 网名归一化 + 疑似冲突告警 |
| 生成式缺陷 | AI 会「看起来对」地漏东西（少封装、漏器件、重复位号） | 完整性判据 + 覆盖率披露 |

> 一句话：**DRC 问「你画得对不对」，FAI 问「你画的是不是要的那块板」。**

## 9. 架构

```
需求 (req.json / 后续由 LLM 从中文生成)
        │
        ▼
  判据引擎 (fai.checks)  ── 18 条判据，A/B/C/D/N/X 六组
        ▲                        │
        │                        ▼
.eprj3 工程 ──► 解析层      报告 (gate.json / GATE.md / GATE.html)
 (记录流)      (fai.eprj3)   + CI 退出码 0/1/2/3

三个入口同源：命令行 check/netlist · 网页 fai serve · MCP fai mcp
```

`.eprj3` 是**文件夹**格式，源文件是 JSON 记录序列（`{"type":...}||{...}|`）。
`fai.eprj3.reader` 只负责信封层（严格），`fai.eprj3.model` 负责语义层（宽容并披露覆盖率）。

`.eprj3` 之外，也直接读嘉立创EDA 导出的工程包 —— `.epro2`（zip 内一个 `.epru` 记录流）或单独的 `.epru`；
v2 时代的 `.eprj2` 是 SQLite，不读，编辑器里「另存为 `.epro2`」再跑即可（读不出来会明确报错，不会返回半截数据）。
语义层解析失败不会崩溃，会让相关判据变成 `UNKNOWN` —— 这正是 `X001` 存在的意义。

## 10. MCP 适配（Agent 入口）

一开始刻意没做：嘉立创EDA CLI 自带 `--mcp stdio`，再包一层像是重复劳动。做完判据之后改了主意——
Agent 缺的不是又一个「操作 editor」的 MCP，而是**一个能判定、且判完给证据**的 MCP。
两者职责不同：easyeda-agent 让 AI 动手，FAI 让 AI 交卷前先自检。

现在 `python -m fai mcp` 起一个 stdio 服务，只包三件事（与命令行同一套判据、同一份报告）：

| 工具 | 作用 | 与 CLI 的对应 |
| --- | --- | --- |
| `check` | 跑判据，回结论 + 计数 + 未通过项（带首条证据） | `fai check` / `fai netlist` |
| `rules` | 列出判据与依据，可按组过滤 | `fai rules` |
| `report` | 只回报告路径与摘要（明细已看过时用） | `fai check --quiet` |

实现上守两条：**工具失败回 `isError: true` 而不是让服务崩**；**不在 MCP 层另写规则**，
判决与 CLI 走同一个 `run_all()`。本机验证方式：`tests/test_mcp.py` 10 项单测（含一条真实子进程管道），
**尚未**接入 Claude Desktop / Cursor 等真实客户端实测——这一条写在限制里，不藏。

## 11. 当前限制（诚实清单）

- **判据覆盖 18 条**（工程包 14 条 + 网表 4 条），其中 8 条是启发式（`B201` / `D301` / `A104` / `A105` / `C302` / `D304` / `N101` / `N102`），默认只告警，`--strict` 才拦。
- **网表只认 KiCad 的 s-expression 格式（`.net`）**：AD/Eagle 需先在各自 EDA 里导出 KiCad 网表；其他格式明确报错，不猜。工程包里没有网表时，涉及连接关系的判据不跑，报告会写明原因。
- **测试案例是构造的 fixture，且未过官方校验器**：三个案例按 `.eprj3` 目录结构与记录信封（`{"type":...}||{...}|`）构造，**信封合规、schema 宽松** —— 用 `lceda-pro format validate` 跑会报 19 个错误（缺 `zIndex`/`partId`/`attrs` 等编辑器总是写出的必填字段），因为它们的用途是回归判据逻辑，不是拿去打开。真实工程里这些字段一定存在，取值路径也已按客户端实测对齐，详见 [真实格式笔记](真实格式笔记.md)。真实工程请先跑 `python -m fai types <工程>`；字段解析不到时相关判据会返回 `UNKNOWN` 而不是猜。
- **一个例外（2026-12-08 补）**：`examples/canonical/mini.epcb` 是唯一**过官方校验器**的文件（`lceda-pro format validate` → `ok:true`，0 error / 0 warning），由 `scripts/gen_canonical.py` 确定性生成、`tests/test_canonical.py` 钉住口径。它证明「我们读得懂官方承认的合法文件」；三个 case 里的 sch/pcb 仍是构造文件，用途是覆盖判据场景而不是当格式范本。
- **PCB Source API 侧**：本项目不做 PCB 编辑，只读；不依赖 alpha 的 PCB Source API。
- **A101 的判定面是「封装覆盖率更高的一侧」**：实测嘉立创EDA 4.1.126 的原理图实例**全部不带** `Footprint`（封装在 PCB 侧 `Device → Footprint` 引用上），所以真实工程判 PCB 侧、合成夹具判原理图侧；判定依据（覆盖率）写在结论里。电源口/网络标签（ATTR `Global Net Name`）不参与 A101/A102，也不进 BOM。
- **位号字段可能被器件值覆盖**：真实工程包里见过 `Designator: 10U` 这种数据，A102 对非标准格式只报 `WARN`（不影响几何，但 BOM/坐标文件会错），缺失与合法位号重复才阻断。
- **兼容性实测表目前为空**（见下节），待跑分后填入。
- **MCP 只做过本机 JSON-RPC 冒烟与单测**：没在 Claude Desktop / Cursor / Cherry Studio 这些真实客户端里点过。"能被 Agent 调用"这句话目前只算到「协议对得上」，没算到「装进客户端跑通」。

## 12. 兼容性实测（模型接入加分项）

同一版本、同一组测试样例，逐家模型实测。表格只填**实测通过**的结果。

| 模型 | 版本 | 运行命令 | 样例 | 预期 | 实测 | 日期 |
| --- | --- | --- | --- | --- | --- | --- |
| _待测_ | | | | | | |

> 说明：这一项验证的是「同一个需求，不同模型画出来的板，被同一套判据能否区分出优劣」。
> 它同时是本项目社区内容《AI 画板翻车榜》的评测口径。

## 13. 路线图

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| v0.1 | 解析层 + 10 条判据 + 3 用例 + 报告 | ✅ 本次 |
| v0.2 | 网表导入（连接性判据）、需求解析（中文 → req.json） | ✅ 已完成 |
| v0.3 | 真实工程回归（`.epro2` 可解析；等有器件的真实板子）+ 误报率统计 | 🟡 进行中 |
| v0.4 | MCP 适配（check / rules / report）+ GitHub Action | ✅ 已完成（2026-12-09） |
| v0.5 | 兼容性实测表 + 翻车榜 | 计划 |

## 14. 许可

MIT。判据依据全部来自公开标准与公开工艺能力说明（IPC-2221 / IPC-2222 / IPC-7351、嘉立创公开工艺能力、器件手册），不含任何未公开的内部工艺数据。
