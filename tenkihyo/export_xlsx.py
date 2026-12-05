# -*- coding: utf-8 -*-
"""転記表Excelの出力。元の転記表の様式(1地番=1シート・A〜G列・4行目から)を雛形から複製して保つ。"""
import math
import unicodedata
from copy import copy
from pathlib import Path
from typing import Dict, Optional

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from .config import APP_DIR, Settings
from .model import COL_KEYS, Parcel

TEMPLATE = APP_DIR / "templates" / "転記表_様式.xlsx"
FILL = {"低": "F8CBAD", "中": "FFF2CC"}
BAD = '[]:*?/\\'


def sheet_title(num: str, used) -> str:
    t = "".join("－" if c in BAD else c for c in (num or "地番不明"))[:31]
    base, i = t, 2
    while t in used:
        t = (base[:28] + f"_{i}")
        i += 1
    return t


def _width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "FWA" else 1 for c in s)


def _fit_height(ws, r: int):
    """折り返しの行数に合わせ、元のシートと同じ 18.75pt 単位で高さを決める。"""
    lines = 1
    for c in range(1, 8):
        v = ws.cell(r, c).value
        if v:
            w = ws.column_dimensions[ws.cell(r, c).column_letter].width or 8.43
            lines = max(lines, math.ceil(_width(str(v)) / max(w * 1.0, 1)))
    if lines > 1:
        ws.row_dimensions[r].height = 18.75 * lines


def export(parcels: Dict[str, Parcel], out_path: str, settings: Settings, base_xlsx: Optional[str] = None,
           notes=None, addresses: Optional[Dict[str, str]] = None) -> str:
    """base_xlsx を指定すると、その転記表のコピーに地番シートを追加・置換する(他のシートは触らない)。"""
    wb = openpyxl.load_workbook(base_xlsx or TEMPLATE)
    tpl_wb = openpyxl.load_workbook(TEMPLATE)
    tws = tpl_wb["様式"]
    # 雛形シートを出力ブックへ複製(base がある場合も様式は同じ)
    if "様式" in wb.sheetnames:
        tpl = wb["様式"]
    else:
        tpl = wb.create_sheet("様式")
        for row in tws.iter_rows():
            for c in row:
                n = tpl.cell(c.row, c.column, c.value)
                if c.has_style:
                    n._style = copy(c._style)
        for k, d in tws.column_dimensions.items():
            tpl.column_dimensions[k].width = d.width
        for mr in tws.merged_cells.ranges:
            tpl.merge_cells(str(mr))
        tpl.sheet_properties.tabColor = copy(tws.sheet_properties.tabColor)
    used = set(wb.sheetnames)
    memo = []
    for num, p in parcels.items():
        name = num
        if name in wb.sheetnames:
            del wb[name]
            used.discard(name)
        name = sheet_title(num, used)
        used.add(name)
        ws = wb.copy_worksheet(tpl)
        ws.title = name
        ws.freeze_panes = "A4"
        addr = settings.address_prefix if addresses is None else addresses.get(num, "")
        ws["B1"] = f"{addr}{num}"
        last = ws.max_row
        r0 = 4
        data_rows = [r for r in p.rows if not r.meta.get("skip")]
        for i, r in enumerate(data_rows):
            rr = r0 + i
            if rr > last:                       # 雛形の罫線範囲を超えたら、最終行の書式をコピー
                for c in range(1, 8):
                    ws.cell(rr, c)._style = copy(ws.cell(last, c)._style)
            ws.cell(rr, 1, r.date)
            for ci, key in enumerate(COL_KEYS[1:], start=2):
                v = getattr(r, key)
                if v:
                    ws.cell(rr, ci, v)
            if settings.paint_cells and r.conf in FILL and not r.approved:
                for ci in range(1, 8):
                    if ws.cell(rr, ci).value:
                        ws.cell(rr, ci).fill = PatternFill("solid", fgColor=FILL[r.conf])
            _fit_height(ws, rr)
        for r in p.rows:
            if r.meta.get("skip") or r.flags or r.conf != "高" or r.note:
                memo.append((num, r.date, r.kind() or "(列に入らない記載)", r.conf, "；".join(r.flags),
                             r.note, r.source, r.meta.get("srcfile", ""), "確認済み" if r.approved else ""))
        for s in p.skipped:
            if not any(s in m[5] for m in memo if m[0] == num):
                memo.append((num, "", "対象外の記載", "", "", s, "", "", ""))
    if "様式" in wb.sheetnames and not base_xlsx:
        del wb["様式"]
    elif "様式" in wb.sheetnames and base_xlsx and "様式" not in openpyxl.load_workbook(base_xlsx).sheetnames:
        del wb["様式"]
    # 確認メモ(転記表の様式は崩さず、別シートに要確認事項をまとめる)
    if "確認メモ" in wb.sheetnames:
        del wb["確認メモ"]
    ms = wb.create_sheet("確認メモ")
    head = ["地番", "変更年月日", "種別", "確度", "要確認の理由", "備考・対象外の記載", "出典", "元ファイル・頁", "状態"]
    for i, h in enumerate(head, 1):
        c = ms.cell(1, i, h)
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="D9D9D9")
    for j, m in enumerate(memo, 2):
        for i, v in enumerate(m, 1):
            ms.cell(j, i, v).alignment = Alignment(wrap_text=True, vertical="top")
    for k, w in zip("ABCDEFGHI", (14, 12, 16, 6, 40, 50, 14, 28, 10)):
        ms.column_dimensions[k].width = w
    if notes:
        j = len(memo) + 3
        ms.cell(j, 1, "他の地番との突き合わせ").font = Font(bold=True)
        for n in notes:
            j += 1
            ms.cell(j, 1, n)
    ms.freeze_panes = "A2"
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path
