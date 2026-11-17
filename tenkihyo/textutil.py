# -*- coding: utf-8 -*-
"""文字列の整え方(地番・会社名・旧字体)。"""
import re
import unicodedata

from .wareki import kan_text_to_arabic, norm

OLD_TO_NEW = {"會": "会", "區": "区", "參": "参", "圖": "図", "學": "学", "國": "国", "體": "体", "從": "従",
              "輛": "両", "臺": "台", "廣": "広", "邊": "辺", "濱": "浜", "歲": "歳", "賣": "売", "證": "証",
              "號": "号", "擔": "担", "點": "点", "舊": "旧", "寫": "写", "當": "当", "團": "団", "權": "権",
              "營": "営", "關": "関", "藏": "蔵", "劃": "画", "變": "変", "更": "更", "稅": "税", "貳": "弐",
              "壹": "壱", "屬": "属", "處": "処", "對": "対", "續": "続", "鐵": "鉄", "經": "経", "總": "総"}
_HYPHENS = "‐‑‒–—―−－ー"

_PARCEL_PAT = (r"(?P<mata>又)?(?P<a>\d{1,4})(?:番|[-" + _HYPHENS + r"])?(?P<b>\d{1,3})?"
               r"(?:[-" + _HYPHENS + r"](?P<c>\d{1,3}))?")


def to_new_chars(s: str) -> str:
    return "".join(OLD_TO_NEW.get(ch, ch) for ch in s)


def norm_hyphen(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    for h in _HYPHENS:
        s = s.replace(h, "-")
    return s


def parcel_str(a, b=None, c=None, mata=False) -> str:
    s = ("又" if mata else "") + str(a)
    if b:
        s += f"-{b}"
    if c:
        s += f"-{c}"
    return s


def find_parcels(text: str):
    """文中の地番を探す。「3868番7」「3868-7」「又3890-3」「参八六八番弐」。[(地番, span)]"""
    t = kan_text_to_arabic(norm_hyphen(norm(text)))
    out = []
    for m in re.finditer(r"(又)?(\d{1,4})(?:番(\d{1,3})?|-(\d{1,3}))?(?:-(\d{1,3}))?", t):
        a = m.group(2)
        if len(a) < 2:           # 1桁の数は日付や順位であることが多い
            continue
        b = m.group(3) or m.group(4)
        c = m.group(5)
        # 「…年」「…月」「…日」「…号」「…条」に続く数は地番ではない
        pre = t[max(0, m.start() - 1):m.start()]
        post = t[m.end():m.end() + 1]
        if post in ("年", "月", "日", "条", "項", "平", "歳", "号", "第", "回"):
            continue
        out.append((parcel_str(a, b, c, bool(m.group(1))), m.span()))
    return out


def norm_parcel(text: str) -> str:
    """地番1つを「3868-2」の形にする。見つからなければ空。"""
    r = find_parcels(text)
    return r[0][0] if r else ""


def clean_name(s: str) -> str:
    """所有者名: 空白を除き、(株)と㈱を「株式会社」に寄せず、そのまま(資料どおり)返す。"""
    s = unicodedata.normalize("NFKC", s or "")
    s = re.sub(r"\s+", "", s)
    return s


def only_cjk_digits(s: str) -> str:
    return kan_text_to_arabic(s)
