"""FAI — AI 硬件验收台。

一句话：需求进，板子出，一纸带证据的验收单。

模块：
    fai.eprj3   .eprj3 工程解析（记录流 -> 语义模型）
    fai.checks  判据（X 自证 / A 完整性 / B 一致性 / C 电气 / D 可制造）
    fai.req     需求文件
    fai.report  报告渲染（gate.json / GATE.md / GATE.html）
    fai.netname 网名归一化
"""

__version__ = "0.1.0"
__all__ = ["__version__"]
