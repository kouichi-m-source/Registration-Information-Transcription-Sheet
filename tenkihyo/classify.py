# -*- coding: utf-8 -*-
"""ページの種類(現行登記簿/旧登記簿/土地台帳)と欄(表題部/甲区…)、地番を判定する。"""
import re
from typing import List

from .model import (DOC_DAICHO, DOC_GENBO, DOC_KYUU, DOC_OTHER, Line, Page)
from .textutil import find_parcels, norm_hyphen, norm_parcel
from .wareki import norm

KW_GENBO = ["全部事項証明書", "不動産番号", "整理番号", "調製"]
KW_DAICHO = ["台帳", "臺帳", "地租", "等級", "事故", "主任所", "所有主", "賃貸価格", "発記", "登記年月日", "所有質取主"]
KW_KYUU = ["表題部", "甲区", "乙区", "事項欄", "順位番号", "原因及びその日付", "登記の日付", "土地登記簿",
           "登記用紙", "権利部", "(権利ノ)", "表示欄"]


def _text(lines: List[Line]) -> str:
    return "".join(norm(l.text) for l in lines)


def classify_page(page: Page) -> None:
    lines = page.lines + page.lines_koten
    t = _text(lines)
    if sum(k in t for k in KW_GENBO) >= 2 and ("全部事項証明書" in t or "不動産番号" in t):
        page.doc_type = DOC_GENBO
    elif sum(k in t for k in KW_DAICHO) >= 3 or "土地台帳" in t or "土地臺帳" in t or (
            t.startswith("所在") and "門司" not in t[:2] and len(t) < 40 and "全部事項" not in t):
        page.doc_type = DOC_DAICHO
    elif sum(k in t for k in KW_KYUU) >= 2:
        page.doc_type = DOC_KYUU
    else:
        page.doc_type = DOC_OTHER
    page.section = _section(page, t)
    # 文字がほとんど無いページ(法務局の印だけ、白紙など)
    chars = sum(len(l.text) for l in lines if l.conf >= 0.3)
    if page.doc_type == DOC_OTHER and chars < 15:
        page.excluded = True
        page.exclude_reason = "文字がほとんど無い(白紙・印のみ)"


def _section(page: Page, t: str) -> str:
    if page.doc_type == DOC_GENBO:
        return "表題部・甲区"
    if page.doc_type == DOC_DAICHO:
        return "土地台帳"
    if page.doc_type != DOC_KYUU:
        return ""
    # 旧登記簿の欄。見出しの語で判定する
    score = {
        "甲区": sum(t.count(k) for k in ("甲区", "所有権保存", "所有権移転", "所有者")),
        "乙区": t.count("乙区") * 3 + t.count("抵当") + t.count("債権額"),
        "丙区": t.count("丙区") * 3,
        "丁区": t.count("丁区") * 3,
        "戊区": t.count("戊区") * 3,
        "表題部": sum(t.count(k) for k in ("表題部", "地目", "地積", "分筆", "合筆", "原因及びその日付", "登記の日付")),
    }
    best = max(score, key=lambda k: score[k])
    return best if score[best] > 0 else ""


_PARCEL_LINE = re.compile(r"^(又)?\d{3,4}(-\d{1,3}){0,2}$")


def find_parcel(page: Page) -> str:
    """ページから地番を探す。"""
    allines = page.lines + page.lines_koten
    if page.doc_type == DOC_GENBO:
        for l in allines:
            t = norm_hyphen(norm(l.text))
            m = re.search(r"(\d+)丁目(\d+(?:-\d+){0,2})全部事項", t)
            if m:
                return m.group(2)
        for l in allines:
            t = norm(l.text)
            if re.match(r"^\d{3,4}番\d*$", t):
                return norm_parcel(t)
        return ""
    # 旧登記簿・台帳: 余白に手書きされた番号、または表題部の地番欄
    W = max((l.x1 for l in allines), default=1)
    cands = []
    for l in allines:
        t = norm_hyphen(norm(l.text))
        if _PARCEL_LINE.match(t):
            left = l.x0 < W * 0.30
            cands.append((0 if left else 1, -l.conf, t))
    if cands:
        cands.sort()
        return cands[0][2]
    return ""


def assign_parcels(pages: List[Page]) -> None:
    """地番が読めないページは、同じファイルの前のページの地番を引き継ぐ(推測として印を付ける)。"""
    prev_by_file = {}
    for p in pages:
        if p.excluded:
            continue
        if not p.parcel:
            p.parcel = find_parcel(p)
        if p.parcel:
            prev_by_file[p.file] = p.parcel
        elif p.doc_type in (DOC_KYUU,) and p.file in prev_by_file:
            p.parcel = prev_by_file[p.file]
            p.parcel_guess = True
