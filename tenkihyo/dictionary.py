# -*- coding: utf-8 -*-
"""辞書。使うほど増える: 人が直した読み(誤→正)、既存の転記表から取り込んだ名前・地目・用語。
data/dict/words.csv: kind,wrong,right,count,source   kind = name / chimoku / term
wrong が空の行は「正しい語の一覧」(あいまい照合の候補)。"""
import csv
import difflib
from pathlib import Path
from typing import Dict, List, Tuple

from .config import DATA_DIR

CHIMOKU = ["田", "畑", "宅地", "塩田", "鉱泉地", "池沼", "山林", "牧場", "原野", "墓地", "境内地", "運河用地", "水道用地",
           "用悪水路", "ため池", "堤", "井溝", "保安林", "公衆用道路", "公園", "雑種地", "学校用地", "鉄道用地"]
TERMS = ["分筆", "合筆", "地目変更", "換地処分", "所有権移転", "所有権保存", "表示変更", "錯誤", "移記", "株式会社"]


class Dictionary:
    def __init__(self, path: Path = None):
        self.path = Path(path) if path else DATA_DIR / "dict" / "words.csv"
        self.rows: Dict[Tuple[str, str, str], int] = {}     # (kind, wrong, right) -> count
        self.src: Dict[Tuple[str, str, str], str] = {}      # 最後に覚えた時の元ファイル・頁
        self.load()

    # ---- 保存・読込
    def load(self):
        self.rows = {}
        for c in CHIMOKU:
            self.rows[("chimoku", "", c)] = 0
        for t in TERMS:
            self.rows[("term", "", t)] = 0
        if self.path.exists():
            with open(self.path, encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    try:
                        self.rows[(r["kind"], r["wrong"], r["right"])] = int(r.get("count") or 0)
                        if r.get("source"):
                            self.src[(r["kind"], r["wrong"], r["right"])] = r["source"]
                    except Exception:
                        pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(["kind", "wrong", "right", "count", "source"])
            for (k, a, b), n in sorted(self.rows.items()):
                w.writerow([k, a, b, n, self.src.get((k, a, b), "")])

    # ---- 学習
    def learn(self, kind: str, wrong: str, right: str, source: str = ""):
        """人が直した結果を覚える。wrong が空なら「正しい語」として登録。"""
        right = (right or "").strip()
        wrong = (wrong or "").strip()
        if not right:
            return
        if wrong and wrong != right:
            key = (kind, wrong, right)
            self.rows[key] = self.rows.get(key, 0) + 1
            if source:
                self.src[key] = source
        key = (kind, "", right)
        self.rows[key] = self.rows.get(key, 0) + (1 if not wrong or wrong == right else 0)
        if source and key not in self.src:
            self.src[key] = source

    def learn_workbook(self, xlsx_path: str) -> int:
        """既存の転記表(1地番=1シート)から、所有者名・地目を辞書に取り込む。"""
        import openpyxl
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
        n0 = len(self.rows)
        for ws in wb.worksheets:
            if ws["A1"].value != "登記地番":
                continue
            for r in range(4, ws.max_row + 1):
                for col, kind in ((4, "chimoku"), (6, "name"), (7, "name")):
                    v = ws.cell(r, col).value
                    if v and isinstance(v, str) and v.strip():
                        self.learn(kind, "", v.strip())
        self.save()
        return len(self.rows) - n0

    # ---- 参照
    def known(self, kind: str) -> List[str]:
        return sorted({b for (k, a, b) in self.rows if k == kind and not a})

    def fix(self, kind: str, text: str) -> Tuple[str, str]:
        """辞書で直す。戻り値 (結果, 状態) 状態: ''(変更なし) / 'exact'(誤→正の一致で自動修正) / 'suggest'(近い候補・要確認)"""
        t = (text or "").strip()
        if not t:
            return t, ""
        best, bn = None, -1
        for (k, a, b), n in self.rows.items():
            if k == kind and a == t and n > bn:
                best, bn = b, n
        if best:
            return best, "exact"
        known = self.known(kind)
        if t in known:
            return t, ""
        m = difflib.get_close_matches(t, known, n=1, cutoff=0.8)
        if m:
            return m[0], "suggest"
        return t, ""
