# -*- coding: utf-8 -*-
"""辞書。人が直した読み(誤→正)、既存の転記表から取り込んだ名前・地目・用語。
覚えるのは、確度を「高」にして保存したときだけ(project.edit)。
data/dict/words.csv: kind,wrong,right,count,source
  kind = name(所有者・表示) / chimoku(地目) / term / date(変更年月日) / merge(合筆) / split(分筆) / kanchi(換地処分)
wrong が空の行は「正しい語の一覧」(あいまい照合の候補)。date・merge・split・kanchi は誤→正の組だけ覚える。

画像→文字: data/dict/glyphs.csv(image,right,source)と data/dict/images/*.png。
OCRが文字にできなかった箇所を切り抜いて登録し、似た部分があれば候補として出す(自動では置き換えない)。"""
import csv
import difflib
import hashlib
import io
import re
import zipfile
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image

from .config import DATA_DIR

CHIMOKU = ["田", "畑", "宅地", "塩田", "鉱泉地", "池沼", "山林", "牧場", "原野", "墓地", "境内地", "運河用地", "水道用地",
           "用悪水路", "ため池", "堤", "井溝", "保安林", "公衆用道路", "公園", "雑種地", "学校用地", "鉄道用地"]
TERMS = ["分筆", "合筆", "地目変更", "換地処分", "所有権移転", "所有権保存", "表示変更", "錯誤", "移記", "株式会社"]


IMG_NAME = re.compile(r"[0-9a-f]{16}\.png")
MAX_ENTRY = 2 * 1024 * 1024          # 取り込むzip内の画像1枚の上限
MAX_TABLE = 20 * 1024 * 1024         # 同じく一覧(CSV)の上限
MAX_FILES = 5000
PAIR_ONLY = ("date", "merge", "split", "kanchi")      # 「正しい語の一覧」は作らず、誤→正の組だけ覚える種類
KINDS = ("name", "chimoku", "term") + PAIR_ONLY
MAX_SIDE = 800                       # 登録する切り抜きの辺の上限(px)


def _glyph_png(im: Image.Image) -> Tuple[str, bytes]:
    g = im.convert("L")
    if max(g.size) > MAX_SIDE:
        g.thumbnail((MAX_SIDE, MAX_SIDE))
    name = hashlib.sha256(bytes(f"{g.size}", "ascii") + g.tobytes()).hexdigest()[:16] + ".png"
    buf = io.BytesIO()
    g.save(buf, "PNG")
    return name, buf.getvalue()


def find_similar(region: Image.Image, glyphs: List[dict], limit: int = 5, threshold: float = 0.6) -> List[dict]:
    """切り出した範囲の中に、登録した画像と似た部分があるか探す。戻り値: 似ている順の登録(score付き)。"""
    try:
        import cv2
        import numpy as np
    except Exception:
        return []
    if region.size[0] * region.size[1] > 4_000_000:          # ページ全体などは対象外(時間がかかりすぎる)
        return []
    base = np.asarray(region.convert("L"))
    out = []
    for g in glyphs:
        try:
            t = Image.open(g["path"]).convert("L")
        except Exception:
            continue
        best = 0.0
        for k in (0.8, 0.9, 1.0, 1.12, 1.25):
            w, h = int(t.size[0] * k), int(t.size[1] * k)
            if w < 8 or h < 8 or w > base.shape[1] or h > base.shape[0]:
                continue
            tm = np.asarray(t.resize((w, h), Image.LANCZOS))
            if tm.std() < 5:
                continue
            res = cv2.matchTemplate(base, tm, cv2.TM_CCOEFF_NORMED)
            res = res[np.isfinite(res)]
            if res.size:
                best = max(best, float(res.max()))
        if best >= threshold:
            out.append(dict(g, score=min(1.0, best)))
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


class Dictionary:
    def __init__(self, path: Path = None):
        self.path = Path(path) if path else DATA_DIR / "dict" / "words.csv"
        self.rows: Dict[Tuple[str, str, str], int] = {}     # (kind, wrong, right) -> count
        self.src: Dict[Tuple[str, str, str], str] = {}      # 最後に覚えた時の元ファイル・頁
        self.glyph_csv = self.path.parent / "glyphs.csv"
        self.img_dir = self.path.parent / "images"
        self.glyphs: Dict[str, Dict[str, str]] = {}         # 画像ファイル名 -> {"right":, "source":}
        self.load()
        self.load_glyphs()

    # ---- 画像→文字
    def load_glyphs(self):
        self.glyphs = {}
        if self.glyph_csv.exists():
            with open(self.glyph_csv, encoding="utf-8-sig", newline="") as f:
                for r in csv.DictReader(f):
                    name = r.get("image") or ""
                    if IMG_NAME.fullmatch(name) and r.get("right") and (self.img_dir / name).exists():
                        self.glyphs[name] = {"right": r["right"], "source": r.get("source") or ""}

    def _glyph_text(self) -> str:
        buf = io.StringIO(newline="")
        w = csv.writer(buf)
        w.writerow(["image", "right", "source"])
        for name, g in self.glyphs.items():
            w.writerow([name, g["right"], g["source"]])
        return buf.getvalue()

    def save_glyphs(self):
        self.glyph_csv.parent.mkdir(parents=True, exist_ok=True)
        with open(self.glyph_csv, "w", encoding="utf-8-sig", newline="") as f:
            f.write(self._glyph_text())

    def add_glyph(self, im: Image.Image, right: str, source: str = "") -> str:
        right = (right or "").strip()
        if not right:
            raise ValueError("正しい文字を入れてください。")
        name, data = _glyph_png(im)
        self.img_dir.mkdir(parents=True, exist_ok=True)
        (self.img_dir / name).write_bytes(data)
        self.glyphs[name] = {"right": right, "source": source}
        self.save_glyphs()
        return name

    def edit_glyph(self, name: str, right: str):
        if name in self.glyphs and (right or "").strip():
            self.glyphs[name]["right"] = right.strip()
            self.save_glyphs()

    def delete_glyph(self, name: str):
        if self.glyphs.pop(name, None) is not None:
            self.save_glyphs()
            try:
                (self.img_dir / name).unlink()
            except OSError:
                pass

    def glyph_list(self) -> List[dict]:
        return [dict(g, name=n, path=str(self.img_dir / n)) for n, g in self.glyphs.items()]

    # ---- 一覧の修正・削除
    @staticmethod
    def builtin(key) -> bool:
        k, wrong, right = key
        return not wrong and ((k == "chimoku" and right in CHIMOKU) or (k == "term" and right in TERMS))

    def delete_word(self, key):
        if not self.builtin(key):
            self.rows.pop(key, None)
            self.src.pop(key, None)
            self.save()

    def edit_word(self, key, wrong: str, right: str):
        wrong, right = (wrong or "").strip(), (right or "").strip()
        if self.builtin(key) or key not in self.rows or not right:
            return
        n, s = self.rows.pop(key), self.src.pop(key, "")
        new = (key[0], "" if wrong == right else wrong, right)
        self.rows[new] = self.rows.get(new, 0) + n
        if s:
            self.src[new] = s
        self.save()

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

    # ---- 書き出し・取り込み(共有用)
    def _word_text(self) -> str:
        buf = io.StringIO(newline="")
        w = csv.writer(buf)
        w.writerow(["kind", "wrong", "right", "count", "source"])
        for (k, a, b), n in sorted(self.rows.items()):
            w.writerow([k, a, b, n, self.src.get((k, a, b), "")])
        return buf.getvalue()

    def export_to(self, path) -> Tuple[int, int]:
        """辞書(文字と画像)を1つのzipに書き出す。戻り値: (文字の件数, 画像の件数)"""
        self.save()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("words.csv", "\ufeff" + self._word_text())
            z.writestr("glyphs.csv", "\ufeff" + self._glyph_text())
            for name in self.glyphs:
                z.write(self.img_dir / name, "images/" + name)
        return len(self.rows), len(self.glyphs)

    def import_from(self, path) -> Tuple[int, int, int, int]:
        """他の人の辞書(zip、または以前のCSV)を足し合わせる(上書きしない)。
        戻り値 (新しい項目, 回数を合算した項目, 読み飛ばした行, 新しい画像)"""
        if not zipfile.is_zipfile(path):
            with open(path, encoding="utf-8-sig", newline="") as f:
                return self._merge_words(f) + (0,)
        with zipfile.ZipFile(path) as z:
            infos = {i.filename: i for i in z.infolist()[:MAX_FILES]}

            def read(name, limit=MAX_ENTRY):        # 決まった名前だけを読む(zip内の経路は使わない)
                i = infos.get(name)
                if i is None or i.file_size > limit:
                    return None
                return z.read(i)

            words = read("words.csv", MAX_TABLE)
            if words is None:
                raise ValueError("辞書のファイルではありません(words.csv がないか、大きすぎます)")
            a, mg, sk = self._merge_words(io.StringIO(words.decode("utf-8-sig"), newline=""))
            added_img = 0
            table = read("glyphs.csv", MAX_TABLE)
            rows = csv.DictReader(io.StringIO(table.decode("utf-8-sig"), newline="")) if table else []
            for r in rows:
                name, right = r.get("image") or "", (r.get("right") or "").strip()
                data = read("images/" + name) if IMG_NAME.fullmatch(name) else None
                if not data or not right:
                    sk += 1
                    continue
                try:
                    im = Image.open(io.BytesIO(data), formats=["PNG"])
                    if im.size[0] > MAX_SIDE or im.size[1] > MAX_SIDE:
                        raise ValueError("大きすぎる画像")
                    new_name, png = _glyph_png(im)          # 画像は読み直して作り直す
                except Exception:
                    sk += 1
                    continue
                if new_name not in self.glyphs:
                    self.img_dir.mkdir(parents=True, exist_ok=True)
                    (self.img_dir / new_name).write_bytes(png)
                    self.glyphs[new_name] = {"right": right, "source": r.get("source") or ""}
                    added_img += 1
        self.save_glyphs()
        return a, mg, sk, added_img

    def _merge_words(self, f) -> Tuple[int, int, int]:
        added = merged = skipped = 0
        for r in csv.DictReader(f):
            try:
                key = (r["kind"].strip(), (r["wrong"] or "").strip(), (r["right"] or "").strip())
                n = int(r.get("count") or 0)
            except Exception:
                skipped += 1
                continue
            if key[0] not in KINDS or not key[2]:
                skipped += 1
                continue
            if key in self.rows:
                if n:
                    self.rows[key] += n
                    merged += 1
            else:
                self.rows[key] = n
                added += 1
            if r.get("source") and key not in self.src:
                self.src[key] = r["source"]
        self.save()
        return added, merged, skipped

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
        if kind in PAIR_ONLY:
            return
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
