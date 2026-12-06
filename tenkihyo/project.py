# -*- coding: utf-8 -*-
"""作業の全体(取り込み→OCR→仕分け→解析→整合性→出力)と、作業状態の保存。"""
import json
import os
import re
import unicodedata
import shutil
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import aiset
from .classify import assign_parcels, classify_page
from .config import DATA_DIR, Settings, ensure_dirs
from .consistency import finalize, split_meta
from .dictionary import Dictionary
from .export_xlsx import export
from .ingest import file_tag, ingest, rotate_page
from .model import (DOC_DAICHO, DOC_GENBO, DOC_KYUU, DOC_OTHER, Line, Page, Parcel, Row)
from .ocr import KOTEN, LITE, Engine, EngineMissing, detect_rotations
from .parse_current import parse_certificate
from .parse_old import doubt_spots, parse_old_pages
from .textutil import find_parcels
from .wareki import kan2int

BUNDLE = "bundle.json"
BUNDLE_APP = "chiban-bundle"
BUNDLE_VER = 1
OWN_KEYS = ("app", "ver", "meta", "common", "tenki")      # 転記表アプリが書く部分。ほか(hensen など)は持ち越す

Progress = Callable[[str, int, int, str], None]      # (フェーズ, 現在, 全体, メッセージ)
UNKNOWN = "(地番不明)"


def _line(d):
    return Line(**d)


class Project:
    def __init__(self, settings: Settings = None, work: Path = None):
        ensure_dirs()
        self.settings = settings or Settings.load()
        self.work = Path(work) if work else DATA_DIR / "work"
        self.work.mkdir(parents=True, exist_ok=True)
        self.pages: List[Page] = []
        self.parcels: Dict[str, Parcel] = {}
        self.spots: List[aiset.Spot] = []
        self.notes: List[str] = []
        self.deleted: List[dict] = []          # 削除した行 [{"parcel":, "row":Row}]
        self.dic = Dictionary()
        self.addresses: Dict[str, str] = {}    # 人が入力・修正した所在 {地番: 所在}。自動で読んだ値より優先
        self.dirty = False                     # 最後にファイルへ保存してから変更があるか
        self.file: Optional[Path] = None       # いま開いている保存ファイル
        self._extra: dict = {}                 # 開いたファイルのうち、このアプリが書かない部分(変遷図アプリの hensen など)

    # ------------------------------------------------ 保存
    def save(self):
        """作業用フォルダへの自動保存(異常終了からの復元用)。変更ありの印も付ける。"""
        self.dirty = True
        d = {"pages": [asdict(p) for p in self.pages],
             "parcels": {k: asdict(v) for k, v in self.parcels.items()},
             "spots": [asdict(s) for s in self.spots], "notes": self.notes,
             "deleted": [{"parcel": d["parcel"], "row": asdict(d["row"])} for d in self.deleted],
             "addresses": self.addresses}
        (self.work / "project.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    def load(self) -> bool:
        p = self.work / "project.json"
        if not p.exists():
            return False
        d = json.loads(p.read_text(encoding="utf-8"))
        self.pages = []
        for x in d["pages"]:
            x["lines"] = [_line(l) for l in x["lines"]]
            x["lines_koten"] = [_line(l) for l in x["lines_koten"]]
            self.pages.append(Page(**x))
        self.parcels = {}
        for k, v in d["parcels"].items():
            rows = []
            for r in v["rows"]:
                r["box"] = tuple(r["box"]) if r.get("box") else None
                rows.append(Row(**r))
            v["rows"] = rows
            self.parcels[k] = Parcel(**v)
        self.spots = [aiset.Spot(**s) for s in d["spots"]]
        self.notes = d.get("notes", [])
        self.addresses = dict(d.get("addresses") or {})
        if "addresses" not in d and d.get("address"):      # 以前の形式(全地番で1つ)は、各地番に引き継ぐ
            self.addresses = {k: d["address"] for k in self.parcels}
        n = 0
        for pc in self.parcels.values():
            for r in pc.rows:
                n += 1
                r.rid = n
        self.deleted = []
        for d in d.get("deleted", []):
            r = d["row"]
            r["box"] = tuple(r["box"]) if r.get("box") else None
            self.deleted.append({"parcel": d["parcel"], "row": Row(**r)})
        return True

    # ------------------------------------------------ 保存ファイル(.tenkihyo) / 起動・終了の扱い
    @property
    def has_work(self) -> bool:
        return bool(self.pages or self.parcels or self.deleted)

    @property
    def _marker(self) -> Path:
        return self.work / ".running"

    def startup(self) -> bool:
        """起動時に呼ぶ。前回が異常終了で作業が残っていれば True(復元するかは呼び出し側が決める)。
        それ以外は作業用フォルダを空にして始める。"""
        crashed = self._marker.exists() and (self.work / "project.json").exists()
        if crashed:
            try:
                crashed = bool(json.loads((self.work / "project.json").read_text(encoding="utf-8")).get("pages"))
            except Exception:
                crashed = False
        if not crashed:
            self.discard_work()
        self._marker.write_text("running", encoding="utf-8")
        return crashed

    def restore_crashed(self) -> bool:
        ok = self.load()
        self.dirty = ok
        return ok

    def discard_work(self):
        """編集中のデータを捨てて空にする(辞書には触れない)。"""
        self.pages, self.parcels, self.spots, self.notes, self.deleted = [], {}, [], [], []
        self.addresses = {}
        for sub in ("pages", "cache"):
            shutil.rmtree(self.work / sub, ignore_errors=True)
        try:
            (self.work / "project.json").unlink()
        except OSError:
            pass
        self.dirty = False
        self.file = None

    def close_session(self):
        """正常終了: 作業用フォルダを空にして印を消す。"""
        self.discard_work()
        try:
            self._marker.unlink()
        except OSError:
            pass

    def new_project(self):
        self.discard_work()

    def common_sheets(self) -> list:
        """転記表Excelと同じ中身を、シートごとの二次元配列にしたもの(変遷図アプリが読む `common`)。"""
        import tempfile
        import openpyxl
        from datetime import date, datetime
        from openpyxl.utils.datetime import to_excel
        with tempfile.TemporaryDirectory() as td:
            xp = Path(td) / "t.xlsx"
            self.export(str(xp))
            wb = openpyxl.load_workbook(xp, data_only=True)
            sheets = []
            for ws in wb.worksheets:
                if ws.title == "様式":
                    continue
                rows = []
                for row in ws.iter_rows(values_only=True):
                    row = [to_excel(v) if isinstance(v, (datetime, date)) else v for v in row]
                    while row and row[-1] in (None, ""):
                        row.pop()
                    rows.append(row)
                while rows and not rows[-1]:
                    rows.pop()
                sheets.append({"name": ws.title, "rows": rows})
            wb.close()
        return sheets

    @staticmethod
    def _read_bundle(path):
        """保存ファイル(.chiban=zip)から bundle.json を読む。なければ None。"""
        try:
            with zipfile.ZipFile(path) as z:
                if BUNDLE in z.namelist():
                    return json.loads(z.read(BUNDLE).decode("utf-8-sig"))
        except Exception:
            pass
        return None

    def save_file(self, path) -> Path:
        """いまの作業を `.chiban`(zip: bundle.json + pages/画像)に保存する。
        変遷図アプリが書いた部分(hensen など)は、保存の直前にディスクから読み直して、そのまま持ち越す。"""
        path = Path(path)
        self.save()
        d = json.loads((self.work / "project.json").read_text(encoding="utf-8"))
        for pg in d["pages"]:
            pg["image"] = "pages/" + Path(pg["image"]).name
        extra = dict(self._extra)
        for cand in (path, self.file):                    # 最新のディスクの内容を優先
            if cand and Path(cand).exists():
                b = self._read_bundle(cand)
                if b is not None:
                    extra = {k: v for k, v in b.items() if k not in OWN_KEYS}
                    break
        from datetime import datetime, timezone
        bundle = {"app": BUNDLE_APP, "ver": BUNDLE_VER,
                  "meta": {"tenkiSavedAt": datetime.now(timezone.utc).isoformat()},
                  "common": {"sheets": self.common_sheets()}, "tenki": d}
        bundle.update(extra)
        tmp = path.with_name(path.name + ".tmp")
        with zipfile.ZipFile(tmp, "w") as z:
            z.writestr(BUNDLE, json.dumps(bundle, ensure_ascii=False), compress_type=zipfile.ZIP_DEFLATED)
            for pg in self.pages:
                im = Path(pg.image)
                if im.exists():
                    z.write(im, "pages/" + im.name, compress_type=zipfile.ZIP_STORED)
        os.replace(tmp, path)
        self._extra = extra
        self.file = path
        self.dirty = False
        return path

    def open_file(self, path) -> None:
        """保存ファイル(.chiban、または旧形式の .tenkihyo)を開く(いまの作業は捨てる)。"""
        path = Path(path)
        legacy = False
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if BUNDLE in names:
                b = json.loads(z.read(BUNDLE).decode("utf-8-sig"))
                if b.get("app") != BUNDLE_APP:
                    raise ValueError("地番データ(.chiban)ではありません")
                d = b.get("tenki")
                if not isinstance(d, dict) or "pages" not in d:
                    raise ValueError("転記表作成アプリの作業データが入っていません"
                                     "(地番変遷図作成アプリだけで作られたファイルです)")
                extra = {k: v for k, v in b.items() if k not in OWN_KEYS}
            elif "project.json" in names:                  # 旧形式(.tenkihyo)
                d = json.loads(z.read("project.json").decode("utf-8"))
                if "pages" not in d:
                    raise ValueError("転記表作成アプリの保存ファイルではありません")
                legacy, extra = True, {}
            else:
                raise ValueError("転記表作成アプリの保存ファイルではありません")
            self.discard_work()
            pages_dir = self.work / "pages"
            pages_dir.mkdir(parents=True, exist_ok=True)
            for name in names:
                if name.startswith("pages/") and not name.endswith("/"):
                    out = pages_dir / Path(name).name          # 階層は作らない(安全のため)
                    out.write_bytes(z.read(name))
        for pg in d["pages"]:
            pg["image"] = str(pages_dir / Path(pg["image"]).name)
        d.pop("format", None)
        (self.work / "project.json").write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        self.load()
        self._extra = extra
        self.file = None if legacy else path               # 旧形式は「名前を付けて保存」で .chiban にする
        self.dirty = False

    # ------------------------------------------------ 実行
    def clear(self):
        """読み込み済みのデータをすべて消す(新規にやり直す)。"""
        self.pages, self.parcels, self.spots, self.notes, self.deleted = [], {}, [], [], []
        self.addresses = {}
        shutil.rmtree(self.work / "pages", ignore_errors=True)
        shutil.rmtree(self.work / "cache", ignore_errors=True)
        self.save()
        self.dirty = False

    def run(self, paths, progress: Optional[Progress] = None):
        """新規に読み込む(既存のデータは消す)。"""
        self.clear()
        self.add_files(paths, progress)

    def add_files(self, paths, progress: Optional[Progress] = None) -> int:
        """資料を追加で読み込む。読み込み済みのファイルは飛ばし、既存の行・承認・手入力は残す。戻り値: 新しいページ数"""
        pr = progress or (lambda *a: None)
        s = self.settings
        lite, koten = Engine(LITE, s), Engine(KOTEN, s)
        if not lite.available():
            raise EngineMissing("OCRエンジン(NDLOCR-Lite)が未導入です。setup_windows.bat を実行してください。")
        pr("取り込み", 0, 1, "ファイルを読み込み中")
        have = {Path(p.image).stem.split("_")[-1] for p in self.pages}
        start = max([int(p.pid[1:]) for p in self.pages] + [0])
        new = ingest(paths, self.work, s.page_dpi_max, lambda i, n, m: pr("取り込み", i, n, m),
                     start=start, skip_tags=have)
        if not new:
            pr("取り込み", 1, 1, "新しいファイルはありません(読み込み済み)")
            return 0
        self.pages += new
        pr("向きの判定", 0, 1, "ページの向きを判定中")
        rots = detect_rotations(new, lite, koten if koten.available() else None, self.work,
                                lambda m: pr("向きの判定", 0, 1, m))
        for p in new:
            if rots.get(p.pid):
                rotate_page(p, rots[p.pid])
        pr("文字の読み取り", 0, 1, "活字を読み取り中")
        cache = self.work / "cache"
        res = lite.run([Path(p.image) for p in new], cache / "lite", lambda m: pr("文字の読み取り", 0, 1, m))
        for p in new:
            p.lines = res.get(Path(p.image).stem, [])
            classify_page(p)
        if koten.available():
            need = [Path(p.image) for p in new if p.doc_type != DOC_GENBO and not p.excluded]
            if need:
                pr("文字の読み取り", 0, 1, "旧登記簿・台帳を古典籍OCRで読み取り中")
                r2 = koten.run(need, cache / "koten", lambda m: pr("文字の読み取り", 0, 1, m))
                for p in new:
                    p.lines_koten = r2.get(Path(p.image).stem, [])
                    classify_page(p)
        pr("仕分け", 0, 1, "資料の種類と地番を判定中")
        assign_parcels(new)
        self.analyze(pr)
        return len(new)

    # ------------------------------------------------ 出典
    def src_of(self, r: Row) -> str:
        """行の元ファイルと頁。例: sample.pdf 3頁"""
        for p in self.pages:
            if p.pid == r.page:
                return f"{Path(p.file).name} {p.index}頁"
        return ""

    @staticmethod
    def _key(r: Row):
        return (r.page, tuple(int(v) for v in r.box)) if r.page and r.box else None

    def analyze(self, progress: Optional[Progress] = None, rename: Optional[Dict[str, str]] = None):
        pr = progress or (lambda *a: None)
        keep: Dict[str, List[Row]] = {}
        for num, pc in self.parcels.items():
            kept = [r for r in pc.rows if r.approved or r.meta.get("manual") or r.meta.get("keep")]
            keep.setdefault((rename or {}).get(num, num), []).extend(kept)
        self.parcels = {}
        groups: Dict[str, List[Page]] = {}
        gen_groups: Dict[str, List[Page]] = {}
        for p in self.pages:
            if p.excluded:
                continue
            key = p.parcel or UNKNOWN
            (gen_groups if p.doc_type == DOC_GENBO else groups).setdefault(key, []).append(p)
        n = len(gen_groups) + len(groups)
        i = 0
        for key, pgs in gen_groups.items():
            i += 1
            pr("解析", i, n, f"現行登記簿 {key}")
            pc = parse_certificate(pgs)
            pc.number = key
            self.parcels[key] = pc
        for key, pgs in groups.items():
            i += 1
            pr("解析", i, n, f"旧登記簿・台帳 {key}")
            pc = self.parcels.setdefault(key, Parcel(number=key))
            pc.pages += [p.pid for p in pgs]
            pc.rows += parse_old_pages(pgs, key)
        for num, rows in keep.items():             # 人の確認・手入力・AI回答は作り直しで消さない
            if not rows:
                continue
            pc = self.parcels.setdefault(num, Parcel(number=num))
            keys = {self._key(r) for r in rows if self._key(r)}
            pc.rows = [r for r in pc.rows if self._key(r) not in keys] + rows
        pr("整合性", 0, 1, "整合性を確認中")
        self.notes = self._finalize()
        self.find_spots()
        self.auto_address()
        self.save()

    # ------------------------------------------------ 所在・地番の修正
    @staticmethod
    def _address_from_text(t: str) -> str:
        """証明書の見出し行(例「○○県○○市○○区○○町1丁目123-4全部事項証明書」)から、地番を除いた所在を作る。"""
        t = unicodedata.normalize("NFKC", t or "")
        t = re.sub(r"全部事項証明書|\(土地\)|\s+", "", t)
        t = re.sub(r"\d+(?:-\d+){0,2}$", "", t)           # 末尾の地番を除く
        t = re.sub(r"\d+番\d*$", "", t)
        return t if re.search(r"[都道府県].*[市区町村郡]|[市区町村郡]", t) else ""

    @staticmethod
    def _address_key(a: str) -> str:
        """同じ所在かを比べるための形(空白を除き、「一丁目」と「1丁目」は同じ)。"""
        a = re.sub(r"\s+", "", unicodedata.normalize("NFKC", a or ""))
        return re.sub(r"[一二三四五六七八九十]+(?=丁目)", lambda m: str(kan2int(m.group(0))), a)

    @classmethod
    def join_addresses(cls, cand: List[str]) -> str:
        """読んだ順に重複を除いて「/」で繋ぐ。県名の有無だけが違うものは、長い方にまとめる。"""
        out: List[List[str]] = []                      # [比べる形, 表示する文字]
        for a in cand:
            a = (a or "").strip()
            k = cls._address_key(a)
            if not k:
                continue
            for o in out:
                if o[0].endswith(k):
                    break
                if k.endswith(o[0]):
                    o[0], o[1] = k, a
                    break
            else:
                out.append([k, a])
        return "/".join(o[1] for o in out)

    def auto_address(self):
        """地番ごとに、その地番の資料(現行登記簿の見出しと表題部)から読んだ所在を入れる。"""
        for num, pc in self.parcels.items():
            cand: List[str] = []
            for p in self.pages:
                if p.doc_type != DOC_GENBO or p.excluded or (p.parcel or UNKNOWN) != num:
                    continue
                for l in p.lines:
                    if l.y0 < 300 and re.search(r"[都道府県]", l.text) and re.search(r"[市区町村郡]", l.text):
                        a = self._address_from_text(l.text)
                        if a:
                            cand.append(a)
                        break
            if pc.address:                              # 表題部の所在欄
                cand.append(pc.address)
            pc.address = self.join_addresses(cand)

    def address_of(self, parcel: str) -> str:
        if parcel in self.addresses:
            return self.addresses[parcel]
        pc = self.parcels.get(parcel)
        return pc.address if pc else ""

    def set_address(self, parcel: str, text: str):
        """人が直した所在を、その地番だけに記録する。空にすると自動で読んだ値に戻る。"""
        text = (text or "").strip()
        if parcel not in self.parcels or text == self.address_of(parcel):
            return
        if text:
            self.addresses[parcel] = text
        else:
            self.addresses.pop(parcel, None)
        self.save()

    def rename_parcel(self, old: str, new: str):
        """地番グループの地番を直す(地番不明の修正にも使う)。同じ地番がすでにあれば統合する。"""
        new = (new or "").strip()
        new_key = new or UNKNOWN
        if new_key == old:
            return
        for p in self.pages:
            if (p.parcel or UNKNOWN) == old:
                p.parcel, p.parcel_guess = ("" if new_key == UNKNOWN else new_key), False
        for d in self.deleted:
            if d["parcel"] == old:
                d["parcel"] = new_key
        moved = self.addresses.pop(old, "")
        if moved:                                       # 手で入れた所在も一緒に移す
            self.addresses[new_key] = self.join_addresses([self.addresses.get(new_key, ""), moved])
        self.analyze(rename={old: new_key})

    def set_page(self, pid: str, parcel: str = None, doc_type: str = None, excluded: bool = None):
        """人がページの地番・種類・除外を指定し、解析をやり直す(承認済みの行は維持しない点に注意)。"""
        for p in self.pages:
            if p.pid == pid:
                if parcel is not None:
                    p.parcel, p.parcel_guess = parcel.strip(), False
                if doc_type:
                    p.doc_type = doc_type
                if excluded is not None:
                    p.excluded = excluded
                    p.exclude_reason = "" if not excluded else "利用者が除外"
        self.analyze()

    def find_spots(self):
        """AI相談の候補: 確度「低」の行 + 機械で読めなかった領域。"""
        pg = {p.pid: p for p in self.pages}
        spots: List[aiset.Spot] = []
        sid = 0
        for num, pc in self.parcels.items():
            for r in pc.rows:
                if r.conf == "低" and not r.approved and r.page in pg and r.box:
                    sid += 1
                    spots.append(aiset.Spot(sid, r.page, list(r.box), num, r.rid, "確度が低い行",
                                            f"OCRの読み: {r.date} {r.kind()} {r.split}{r.merge}{r.chimoku}{r.owner}{r.hyoji}"))
        have = {(s.pid, tuple(s.box) if s.box else None) for s in spots}
        for p, box, why in doubt_spots(self.pages):
            if (p.pid, tuple(box) if box else None) in have:
                continue
            sid += 1
            spots.append(aiset.Spot(sid, p.pid, list(box) if box else None, p.parcel or UNKNOWN, 0, why,
                                    f"{p.doc_type} {p.section}".strip()))
        self.spots = spots

    # ------------------------------------------------ 削除
    @staticmethod
    def _overlap(a, b) -> float:
        ix = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
        sa = max(1, (a[2] - a[0]) * (a[3] - a[1]))
        sb = max(1, (b[2] - b[0]) * (b[3] - b[1]))
        return ix * iy / min(sa, sb)

    @staticmethod
    def _sig(num: str, r: Row):
        return (num, r.date, r.merge, r.split, r.chimoku, r.kanchi, r.owner, r.hyoji,
                str(r.meta.get("split_from")), str(sorted(r.meta.get("split_targets") or [])))

    def _is_deleted(self, num: str, r: Row) -> bool:
        if r.meta.get("manual"):
            return False
        for d in self.deleted:
            if d["parcel"] != num:
                continue
            t = d["row"]
            if t.page and r.page == t.page and t.box and r.box and self._overlap(t.box, r.box) > 0.5:
                return True
            if self._sig(num, t) == self._sig(num, r):
                return True
        return False

    def _finalize(self):
        notes = finalize(self.parcels, self.dic)
        for num, pc in self.parcels.items():       # 削除した行は、再解析・追加読込・補完でも復活させない
            pc.rows = [r for r in pc.rows if not self._is_deleted(num, r)]
        return notes

    def delete_rows(self, parcel: str, rids) -> int:
        pc = self.parcels[parcel]
        rids = set(rids)
        gone = [r for r in pc.rows if r.rid in rids]
        for r in gone:
            self.deleted.append({"parcel": parcel, "row": r})
        pc.rows = [r for r in pc.rows if r.rid not in rids]
        self.save()
        return len(gone)

    def restore_row(self, index: int):
        d = self.deleted.pop(index)
        pc = self.parcels.setdefault(d["parcel"], Parcel(number=d["parcel"]))
        r = d["row"]
        r.rid = 0
        r.meta["manual_restored"] = True
        pc.rows.append(r)
        # 同じ内容の削除記録が他にあれば外す(復活させた行を再び消さないため)
        self.deleted = [x for x in self.deleted if not (x["parcel"] == d["parcel"] and
                        self._sig(x["parcel"], x["row"]) == self._sig(d["parcel"], r))]
        r.meta["keep"] = True
        self.notes = finalize(self.parcels, self.dic)
        self.save()

    def resolve_spot(self, pid: str, box):
        key = tuple(int(v) for v in box) if box else None
        self.spots = [sp for sp in self.spots
                      if not (sp.pid == pid and (tuple(int(v) for v in sp.box) if sp.box else None) == key)]

    # ------------------------------------------------ AI相談セット
    def plan_ai_sets(self) -> List[List[aiset.Spot]]:
        """箇所を、1セット=画像1枚(高さの上限あり)と件数の上限に収まるように分ける。番号はセットごとに1から。"""
        import copy
        pg = {p.pid: p for p in self.pages}
        groups: List[List[aiset.Spot]] = []
        cur, h = [], 0
        for sp in self.spots:
            th = aiset.tile_height(pg[sp.pid], sp.box)
            if cur and (len(cur) >= max(1, self.settings.batch_size) or h + th > aiset.SHEET_MAX_H):
                groups.append(cur)
                cur, h = [], 0
            cur.append(copy.copy(sp))
            h += th
        if cur:
            groups.append(cur)
        for batch in groups:
            for j, sp in enumerate(batch, 1):
                sp.sid = j
        return groups

    def make_ai_sets(self, out_root: Path = None, groups: List[List[aiset.Spot]] = None) -> List[dict]:
        """セットを書き出す。groups は確認画面で選んだ後の組(指定がなければ全部)。"""
        out_root = Path(out_root) if out_root else DATA_DIR / "aiset"
        pg = {p.pid: p for p in self.pages}
        if groups is None:
            groups = self.plan_ai_sets()
        sets = []
        for gi, batch in enumerate([g for g in groups if g], 1):
            for j, sp in enumerate(batch, 1):
                sp.sid = j
            d = out_root / f"セット{gi:02d}"
            if d.exists():
                shutil.rmtree(d)
            sets.append(aiset.make_set(batch, pg, d, self.settings.prompt_name))
        return sets

    def import_answer(self, set_dir: Path, answer_text: str) -> List[str]:
        meta = json.loads((Path(set_dir) / "set.json").read_text(encoding="utf-8"))
        spots = [aiset.Spot(**s) for s in meta["spots"]]
        log = aiset.apply_answers(self.parcels, spots, aiset.parse_answer(answer_text))
        self.notes = self._finalize()
        self.save()
        return log

    # ------------------------------------------------ 人による確認
    @staticmethod
    def _split_meta(r: Row, text: str, parcel: str):
        split_meta(r, text, parcel)

    def edit(self, parcel: str, rid: int, conf: Optional[str] = None, order: Optional[str] = None, **vals):
        """人が値を直した。確度「高」で保存したときだけ、直した読みを辞書に覚えさせる(元ファイル・頁も記録)。
        確度は conf で指定した値になる(指定がなければ今のまま)。順位番号(内部用・出力には出ない)も直せる。"""
        for r in self.parcels[parcel].rows:
            if r.rid != rid:
                continue
            src = self.src_of(r)
            learn = []                         # 辞書に覚えるのは、確度を「高」にして保存したときだけ
            for k, v in vals.items():
                old = getattr(r, k)
                if old != v:
                    kind = {"owner": "name", "hyoji": "name", "chimoku": "chimoku", "date": "date",
                            "merge": "merge", "split": "split", "kanchi": "kanchi"}.get(k)
                    if kind:
                        learn.append((kind, old, v))
                    setattr(r, k, v)
            if order is not None:
                r.meta["order"] = order.strip()
                r.meta["order_fixed"] = bool(order.strip())
                r.flags = [f for f in r.flags if not f.startswith("順位番号を読み取れない")]
            if conf in ("低", "中", "高"):
                r.conf = conf
            r.approved = (r.conf == "高")
            if r.approved:
                for kind, old, v in learn:
                    self.dic.learn(kind, old, v, src)
            r.meta["keep"] = True
            if "split" in vals:
                self._split_meta(r, vals["split"], parcel)
        self.notes = self._finalize()
        self.dic.save()
        self.save()

    def add_row(self, parcel: str, vals: dict, pid: str = "", box=None, order: str = "") -> Row:
        """手で行を追加する。確度は「高」(人が入れたもの)、辞書にも覚える。"""
        parcel = parcel.strip() or UNKNOWN
        pc = self.parcels.setdefault(parcel, Parcel(number=parcel))
        r = Row(page=pid, box=tuple(box) if box else None, conf="高", approved=True, source="手入力",
                meta={"manual": True, "keep": True, "order": (order or "").strip()})
        for k, v in vals.items():
            v = (v or "").strip()
            if v:
                setattr(r, k, v)
        if r.split:
            self._split_meta(r, r.split, parcel)
        src = self.src_of(r)
        for k, kind in (("owner", "name"), ("hyoji", "name"), ("chimoku", "chimoku")):
            if getattr(r, k):
                self.dic.learn(kind, "", getattr(r, k), src)
        self.deleted = [x for x in self.deleted if not (x["parcel"] == parcel and
                        self._sig(parcel, x["row"]) == self._sig(parcel, r))]
        pc.rows.append(r)
        if pid and pid not in pc.pages:
            pc.pages.append(pid)
        self.resolve_spot(pid, box)
        self.notes = self._finalize()
        self.dic.save()
        self.save()
        return r

    def export(self, out_path: str, base_xlsx: str = None) -> str:
        for pc in self.parcels.values():
            for r in pc.rows:
                r.meta["srcfile"] = self.src_of(r)
        return export(self.parcels, out_path, self.settings, base_xlsx, self.notes,
                      {num: self.address_of(num) for num in self.parcels})
