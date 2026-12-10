"""FAI — 网名归一化。

只为一件事服务：判断 "VCC_3V3" 和 "VCC3V3" 是不是同一个网。
这是 AI 画板最高频的隐蔽失败之一 —— 两个名字看起来都属于 3.3V，
但 EDA 认为是两个网，最终 PCB 上两段铜皮不相连，板子不通电，而 DRC 一声不吭。

归一化规则（可解释、可单测）：
    数字串  = 名称里所有连续数字拼起来（"3.3V" -> "33"，"3V3" -> "33"）
    残余核  = 去掉数字、分隔符、电源通用词后剩的部分（"VCC_3V3" -> ""， "D1" -> "D"）
两者都相同、且数字串非空 -> 疑似同一网。
不改 EDA 里的网名，只用来出告警；是否真冲突由人确认。
"""

from __future__ import annotations

import re

RAIL_WORDS = ("VCC", "VDD", "VEE", "VSS", "VBUS", "VBAT", "PWR", "RAIL", "VIN", "VOUT")
_SEP = re.compile(r"[^0-9A-Z]+")
_DIGITS = re.compile(r"\d+")


def digit_key(name: str) -> str:
    return "".join(_DIGITS.findall(name.upper()))


def core_key(name: str) -> str:
    s = name.upper()
    # 极性（差分对）必须保留：HDMI0_EARC+ 与 HDMI0_EARC- 是两个网，绝不能合并。
    # 实测：泰山派 4M 里差分对写作 HDMI0_EARC+ / MIPI_LED+_0（极性在名字中间），
    # 所以按字符判断而不是只看结尾。
    pol = ""
    if "+" in s and not s.lstrip().startswith("+"):
        pol = "+"
    elif re.search(r"-(?=$|_)", s):
        pol = "-"
    s = _SEP.sub("", s)          # 去分隔符
    s = _DIGITS.sub("", s)        # 去数字
    for w in RAIL_WORDS:
        s = s.replace(w, "")
    s = s.replace("V", "")        # 电压标记
    return s + pol


def alias_key(name: str) -> tuple[str, str]:
    """返回用于聚类的键。数字串为空时说明不是「带电压的电源网」，不参与同义判定。"""
    return digit_key(name), core_key(name)


def is_comparable(name: str) -> bool:
    return bool(digit_key(name)) and len(name) <= 40
