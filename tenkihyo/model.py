# -*- coding: utf-8 -*-
"""データの形。転記表の1行(Row)、1ページ(Page)、地番ごとのまとまり(Parcel)。"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# 転記表の列(元の転記表と同じ7列)
COLS = ["変更年月日", "合筆", "分筆", "地目変更", "換地処分", "所有権移転", "表示変更"]
COL_KEYS = ["date", "merge", "split", "chimoku", "kanchi", "owner", "hyoji"]
CONF_ORDER = {"低": 0, "中": 1, "高": 2}

DOC_GENBO = "現行登記簿"
DOC_KYUU = "旧登記簿"
DOC_DAICHO = "土地台帳"
DOC_OTHER = "不明"
DOC_TYPES = [DOC_GENBO, DOC_KYUU, DOC_DAICHO, DOC_OTHER]


@dataclass
class Line:
    """OCRが読んだ1行(座標つき)。"""
    text: str
    conf: float
    x0: int
    y0: int
    x1: int
    y1: int
    vertical: bool = False


@dataclass
class Page:
    pid: str                      # p0001 のような通し番号
    file: str                     # 元ファイル
    index: int                    # 元ファイル内のページ番号(1始まり)
    image: str                    # 取り込み後の画像(PNG)
    dpi: int = 0
    rotation: int = 0             # 適用した回転(度, 時計回り)
    doc_type: str = DOC_OTHER
    section: str = ""             # 表題部 / 甲区 / 乙区 など
    parcel: str = ""              # 地番(半角ハイフン)
    parcel_guess: bool = False    # 前後のページから推測したか
    excluded: bool = False
    exclude_reason: str = ""
    lines: List[Line] = field(default_factory=list)
    lines_koten: List[Line] = field(default_factory=list)
    note: str = ""


@dataclass
class Row:
    """転記表の1行。"""
    date: str = ""
    merge: str = ""
    split: str = ""
    chimoku: str = ""
    kanchi: str = ""
    owner: str = ""
    hyoji: str = ""
    note: str = ""
    conf: str = "中"              # 高/中/低
    source: str = ""              # 例: "現行 p0001" "旧 p0003"
    flags: List[str] = field(default_factory=list)     # 要確認の理由
    approved: bool = False        # 人が確認済みか
    meta: Dict = field(default_factory=dict)           # split_targets, split_from, merge_in, merge_to など
    rid: int = 0
    page: str = ""                # 出典ページ(画像の切り取り用)
    box: Optional[tuple] = None   # 出典の座標 (x0,y0,x1,y1)

    def kind(self) -> str:
        for k, c in (("split", "分筆"), ("merge", "合筆"), ("chimoku", "地目変更"),
                     ("kanchi", "換地処分"), ("owner", "所有権移転"), ("hyoji", "表示変更")):
            if getattr(self, k):
                return c
        return ""


@dataclass
class Parcel:
    number: str
    rows: List[Row] = field(default_factory=list)
    pages: List[str] = field(default_factory=list)
    address: str = ""             # 所在(分かれば)
    log: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)   # 転記表の対象外として除いた記載(工場財団など)
