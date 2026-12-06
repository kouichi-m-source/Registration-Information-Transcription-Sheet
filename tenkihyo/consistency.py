# -*- coding: utf-8 -*-
"""整合性の確認と仕上げ。重複の除去、日付順、分筆・合筆の相互補完、辞書、分筆欄の書き方。"""
from typing import Dict, List

from .dictionary import Dictionary
from .model import Parcel, Row
from .textutil import find_parcels
from .wareki import era_ok, sort_key

SEP = "，"


def _pkey(p: str):
    import re
    return [int(x) for x in re.findall(r"\d+", p)] or [0]


def sort_rows(rows: List[Row]) -> List[Row]:
    def k(r: Row):
        s = sort_key(r.date)
        return (0, s) if s else (1, (9999, 0, 0))
    return sorted(rows, key=k)       # 安定ソート: 同日の並びは元の順


def split_text(origin: str, targets: List[str], survives: bool = True) -> str:
    """分筆欄の書き方。元の地番が消滅していない限り元の地番も書く: 1→2,3 なら「1，2，3へ」。"""
    seen, out = set(), []
    base = ([origin] if survives and origin else []) + list(targets)
    for t in base:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    out.sort(key=_pkey) if False else None
    return SEP.join(out) + "へ" if out else ""


def finalize_split_texts(parcel: Parcel):
    for r in parcel.rows:
        if r.meta.get("split_targets") is not None:
            surv = not r.meta.get("origin_extinct", False)
            r.split = split_text(parcel.number, r.meta["split_targets"], surv)
        elif r.meta.get("split_from"):
            r.split = f"{r.meta['split_from']}から"


def dedupe(rows: List[Row]) -> List[Row]:
    """同じ内容の行を1つにまとめる(現行と旧登記簿に同じ記載がある場合)。確度の高い方を残す。"""
    out: List[Row] = []
    for r in rows:
        dup = None
        for o in out:
            if o.date == r.date and o.merge == r.merge and o.split == r.split and o.chimoku == r.chimoku \
                    and o.owner == r.owner and o.hyoji == r.hyoji and o.kanchi == r.kanchi:
                dup = o
                break
        if dup is None:
            out.append(r)
        else:
            if r.conf == "高" and dup.conf != "高":
                r.source = dup.source + " / " + r.source
                out[out.index(dup)] = r
            else:
                dup.source += " / " + r.source
    return out


def _flag(r: Row, m: str):
    if m not in r.flags:
        r.flags.append(m)


def split_meta(r: Row, text: str, parcel: str):
    """分筆欄の文字から、分筆先・分筆元の記録(meta)を作り直す。"""
    text = (text or "").strip()
    ps = [p for p, _ in find_parcels(text)]
    r.meta.pop("split_targets", None)
    r.meta.pop("split_from", None)
    if text.endswith("から") and ps:
        r.meta["split_from"] = ps[0]
    elif ps:
        r.meta["split_targets"] = [p for p in ps if p != parcel]


DICT_FIELDS = (("owner", "name"), ("hyoji", "name"), ("chimoku", "chimoku"),
               ("date", "date"), ("merge", "merge"), ("split", "split"), ("kanchi", "kanchi"))


def apply_dictionary(parcel: Parcel, d: Dictionary):
    for r in parcel.rows:
        for attr, kind in DICT_FIELDS:
            v = getattr(r, attr)
            if not v or r.approved:
                continue
            nv, st = d.fix(kind, v)
            if st == "exact":
                setattr(r, attr, nv)
                if attr == "split":
                    split_meta(r, nv, parcel.number)
                _flag(r, f"辞書で修正: {v}→{nv}")
            elif st == "suggest" and nv != v:
                _flag(r, f"辞書に近い語: {nv}(読み: {v})")
                if r.conf == "高":
                    r.conf = "中"


def check_row(r: Row):
    if r.date and not era_ok(r.date):
        _flag(r, "日付が元号の範囲外")
        r.conf = "低"
    if not r.date:
        _flag(r, "日付なし")


def cross_check(parcels: Dict[str, Parcel]) -> List[str]:
    """地番どうしの分筆・合筆の食い違いを探し、反対側の記載を補う。戻り値: 未取込の地番などのメモ。"""
    notes = []
    for num, p in list(parcels.items()):
        for r in list(p.rows):
            for t in r.meta.get("split_targets", []) or []:
                if t == num:
                    continue
                q = parcels.get(t)
                if q is None:
                    notes.append(f"{num} の分筆先 {t} の登記簿が未取込です")
                    continue
                if not any(x.meta.get("split_from") == num for x in q.rows):
                    q.rows.append(Row(date=r.date, split=f"{num}から", conf="中", source=f"{num}の分筆から補完",
                                      flags=[f"{num}の分筆の記載から補完。{t}自身の記載で確認"],
                                      meta={"split_from": num}))
            sf = r.meta.get("split_from")
            if sf:
                q = parcels.get(sf)
                if q is None:
                    notes.append(f"{num} の分筆元 {sf} の登記簿が未取込です")
                elif not any(num in (x.meta.get("split_targets") or []) for x in q.rows):
                    q.rows.append(Row(date=r.date, meta={"split_targets": [num]}, conf="中",
                                      source=f"{num}の分筆から補完", flags=[f"{num}の記載から補完。{sf}自身の記載で確認"]))
            for t in r.meta.get("merge_in", []) or []:
                if t != num and t not in parcels:
                    notes.append(f"{num} に合筆された {t} の登記簿が未取込です")
    return sorted(set(notes))


def finalize(parcels: Dict[str, Parcel], d: Dictionary) -> List[str]:
    notes = cross_check(parcels)
    nxt = max([r.rid for p in parcels.values() for r in p.rows] + [0])
    for p in parcels.values():
        finalize_split_texts(p)
        apply_dictionary(p, d)
        for r in p.rows:
            check_row(r)
        p.rows = sort_rows(dedupe(p.rows))
        for r in p.rows:
            if not r.rid:
                nxt += 1
                r.rid = nxt
    return notes
