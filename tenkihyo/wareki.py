# -*- coding: utf-8 -*-
"""和暦・漢数字の変換。転記表の日付表記(S45.9.11 / S45. / S45.9 / ? を含む形)を扱う。"""
import re
import unicodedata

ERA_CODE = {"明治": "M", "大正": "T", "昭和": "S", "平成": "H", "令和": "R"}
ERA_START = {"M": 1868, "T": 1912, "S": 1926, "H": 1989, "R": 2019}
ERA_MAX = {"M": 45, "T": 15, "S": 64, "H": 31, "R": 99}

_DIGIT = {
    "〇": 0, "零": 0, "○": 0, "◯": 0,
    "一": 1, "壱": 1, "壹": 1, "二": 2, "弐": 2, "貳": 2, "貮": 2, "三": 3, "参": 3, "參": 3,
    "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    # 旧字の数字
    "弌": 1, "弍": 2, "弎": 3, "肆": 4, "伍": 5, "陸": 6, "漆": 7, "捌": 8, "玖": 9,
}
_TEN = {"十": 10, "拾": 10, "廿": 20, "卄": 20, "卅": 30, "丗": 30}
_TENS_WHOLE = "廿卄卅丗"                      # 1字で20・30を表す字

# 辞書の一覧に出す「旧字の数字」(最初から入っている。読み取りでも数字として扱う)
OLD_NUMERALS = [(c, str(v)) for c, v in
                [("弌", 1), ("壱", 1), ("壹", 1), ("弍", 2), ("弐", 2), ("貳", 2), ("貮", 2), ("弎", 3), ("参", 3),
                 ("參", 3), ("肆", 4), ("伍", 5), ("陸", 6), ("漆", 7), ("捌", 8), ("玖", 9), ("拾", 10),
                 ("廿", 20), ("卄", 20), ("卅", 30), ("丗", 30)]]
NUM_CLASS = "0-9〇零○◯一二三四五六七八九壱壹弐貳貮参參拾廿卅十百弌弍弎肆伍陸漆捌玖卄丗"
_NUM = "[" + NUM_CLASS + "]+"


def norm(text: str) -> str:
    """全角→半角(NFKC)し、空白を除く。"""
    t = unicodedata.normalize("NFKC", text or "")
    return re.sub(r"\s+", "", t)


def kan2int(s: str):
    """漢数字/算用数字を整数にする。読めなければ None。
    「四五」→45(桁並び)、「二十五」→25、「廿三」→23、「壱壱」→11。"""
    s = unicodedata.normalize("NFKC", s or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    if any(c in s for c in "十拾百" + _TENS_WHOLE):
        total, cur = 0, 0
        for ch in s:
            if ch in _DIGIT:
                cur = cur * 10 + _DIGIT[ch] if cur and False else _DIGIT[ch]
            elif ch.isdigit():
                cur = int(ch)
            elif ch in _TEN:
                if ch in _TENS_WHOLE:
                    total += _TEN[ch]
                    cur = 0
                else:
                    total += (cur if cur else 1) * 10
                    cur = 0
            elif ch == "百":
                total += (cur if cur else 1) * 100
                cur = 0
            else:
                return None
        return total + cur
    out = ""
    for ch in s:
        if ch in _DIGIT:
            out += str(_DIGIT[ch])
        elif ch.isdigit():
            out += ch
        else:
            return None
    return int(out) if out else None


def kan_text_to_arabic(s: str) -> str:
    """文中の漢数字連続を算用数字にする(地番の「百二十三番弐」→「123番2」など)。"""
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(_NUM, lambda m: str(kan2int(m.group(0)) if kan2int(m.group(0)) is not None else m.group(0)), s)


_DATE_RE = re.compile(
    r"(明治|大正|昭和|平成|令和)(元|" + _NUM + r")年(?:(" + _NUM + r")月)?(?:(" + _NUM + r")日)?"
)


def to_code(era: str, y, m=None, d=None) -> str:
    """S45.9.11 / S45.9 / S45. の形にする。"""
    code = ERA_CODE.get(era, era)
    s = f"{code}{y}."
    if m:
        s += f"{m}"
        if d:
            s += f".{d}"
    return s


def find_dates(text: str):
    """文中の和暦日付を探す。[(code, (start, end), era_code, y, m, d)]。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = re.sub(r"\s+", "", t)
    out = []
    for mt in _DATE_RE.finditer(t):
        era, ys, ms, ds = mt.group(1), mt.group(2), mt.group(3), mt.group(4)
        y = 1 if ys == "元" else kan2int(ys)
        if y is None:
            continue
        m = kan2int(ms) if ms else None
        d = kan2int(ds) if ds else None
        out.append((to_code(era, y, m, d), mt.span(), ERA_CODE[era], y, m, d))
    return out


_CODE_RE = re.compile(r"^([MTSHR])(\d+|\?+)\.(?:(\d+|\?+)(?:\.(\d+|\?+))?)?$")


def parse_code(code: str):
    """転記表の日付表記を (era, y, m, d) にする。不明は0。"""
    c = unicodedata.normalize("NFKC", (code or "").strip()).replace("－", "-").replace("．", ".")
    mt = _CODE_RE.match(c)
    if not mt:
        return None
    era = mt.group(1)

    def num(x):
        if not x:
            return 0
        return int(x) if x.isdigit() else 0

    return era, num(mt.group(2)), num(mt.group(3)), num(mt.group(4))


def sort_key(code: str):
    """並べ替え用 (西暦年, 月, 日)。読めなければ None。"""
    p = parse_code(code)
    if not p:
        return None
    era, y, m, d = p
    return (ERA_START[era] + y - 1 if y else ERA_START[era], m, d)


def era_ok(code: str):
    p = parse_code(code)
    if not p:
        return True
    era, y, m, d = p
    if y > ERA_MAX[era]:
        return False
    if m and not 1 <= m <= 12:
        return False
    if d and not 1 <= d <= 31:
        return False
    return True
