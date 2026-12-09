""".eprj3 工程解析层。

    reader  —— 记录流 -> Record 列表（信封层，严格）
    model   —— Record 列表 -> Project 语义模型（语义层，宽容并披露覆盖率）
"""

from .model import Component, Project, find_project_roots, load_project
from .reader import FormatError, Record, parse_file, parse_records

__all__ = [
    "Record",
    "FormatError",
    "parse_records",
    "parse_file",
    "Component",
    "Project",
    "load_project",
    "find_project_roots",
]
