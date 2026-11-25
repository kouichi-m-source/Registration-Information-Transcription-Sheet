# -*- coding: utf-8 -*-
"""国立国会図書館のOCR(NDLOCR-Lite / NDL古典籍OCR-Lite)を、別プロセスで呼び出す。
2つはモジュール名が重なるため、同じプロセスには読み込まず、それぞれのocr.pyを実行する。"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

from PIL import Image

from .config import Settings
from .model import Line, Page

LITE = "ndlocr-lite"
KOTEN = "ndlkotenocr-lite"


class EngineMissing(RuntimeError):
    pass


def _sha(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_YOHAKU = re.compile(r"^[\[\(]?(全自|全白|余自|金白|余日)[\]\)]?$")


def fix_text(t: str) -> str:
    """エンジンの版による定型の読み違いをそろえる(余白が「全自」になる、見出しに「・」が入る等)。"""
    if _YOHAKU.match(t.strip()):
        return "余白"
    return t.replace("受付年月日・受付番号", "受付年月日受付番号")


def parse_json(path: Path) -> List[Line]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    out: List[Line] = []
    contents = d.get("contents", [])
    if contents and isinstance(contents[0], list):
        contents = [c for grp in contents for c in grp]
    for c in contents:
        b = c.get("boundingBox") or []
        if not b:
            continue
        xs = [p[0] for p in b]
        ys = [p[1] for p in b]
        out.append(Line(text=fix_text(c.get("text", "")), conf=float(c.get("confidence", 0) or 0),
                        x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys),
                        vertical=str(c.get("isVertical", "false")).lower() == "true"))
    return out


class Engine:
    def __init__(self, key: str, settings: Settings):
        self.key = key
        self.settings = settings
        self.src = Path(settings.engines_dir) / key / "src"

    def available(self) -> bool:
        return (self.src / "ocr.py").exists()

    def run(self, images: List[Path], cache_dir: Path,
            progress: Optional[Callable[[str], None]] = None) -> Dict[str, List[Line]]:
        """画像の一覧を読み取り、{ファイル名のstem: 行の一覧} を返す。読み取り済みは再利用する。"""
        if not self.available():
            raise EngineMissing(f"{self.key} が見つかりません: {self.src}")
        cache_dir = Path(cache_dir) / self.key
        cache_dir.mkdir(parents=True, exist_ok=True)
        results: Dict[str, List[Line]] = {}
        todo: List[Path] = []
        for im in images:
            im = Path(im)
            j = cache_dir / f"{im.stem}.json"
            k = cache_dir / f"{im.stem}.key"
            if j.exists() and k.exists() and k.read_text() == _sha(im):
                results[im.stem] = parse_json(j)
            else:
                todo.append(im)
        if todo:
            batch = cache_dir / "_batch"
            if batch.exists():
                shutil.rmtree(batch)
            batch.mkdir()
            for im in todo:
                shutil.copy2(im, batch / im.name)
            out = cache_dir / "_out"
            if out.exists():
                shutil.rmtree(out)
            out.mkdir()
            if progress:
                progress(f"{self.key}: {len(todo)}枚を読み取り中")
            cmd = [self.settings.python(), "ocr.py", "--sourcedir", str(batch), "--output", str(out)]
            flags = 0
            if sys.platform == "win32":
                flags = 0x08000000          # コンソールを出さない
            p = subprocess.run(cmd, cwd=str(self.src), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", creationflags=flags)
            if p.returncode != 0:
                raise RuntimeError(f"{self.key} の実行に失敗しました:\n{(p.stderr or p.stdout)[-1500:]}")
            for im in todo:
                j = out / f"{im.stem}.json"
                if j.exists():
                    shutil.copy2(j, cache_dir / f"{im.stem}.json")
                    (cache_dir / f"{im.stem}.key").write_text(_sha(im))
                    results[im.stem] = parse_json(j)
                else:
                    results[im.stem] = []
            shutil.rmtree(batch, ignore_errors=True)
            shutil.rmtree(out, ignore_errors=True)
        return results


def _mean_conf(lines: List[Line]) -> float:
    ls = [l for l in lines if len(l.text) >= 2]
    return sum(l.conf for l in ls) / len(ls) if ls else 0.0


def _quality_ok(lines: List[Line]) -> bool:
    """活字がはっきり読める(=その向きで正しい)かの簡易判定。"""
    good = [l for l in lines if l.conf >= 0.75]
    return len(good) >= 8 and sum(len(l.text) for l in good) >= 60


def _reduced(page: Page, deg: int, out: Path, long_edge: int = 1600) -> Path:
    if not out.exists():
        im = Image.open(page.image)
        r = float(long_edge) / max(im.size)
        if r < 1:
            im = im.resize((int(im.size[0] * r), int(im.size[1] * r)), Image.LANCZOS)
        if deg:
            im = im.rotate(-deg, expand=True)
        im.save(out)
    return out


def detect_rotations(pages: List[Page], lite: Engine, koten: Optional[Engine], work: Path,
                     progress: Optional[Callable[[str], None]] = None) -> Dict[str, int]:
    """各ページの向きを決める。{pid: 時計回りに回す角度}
    1) 活字がはっきり読めるページは、そのまま(0度)。
    2) それ以外は、ファイルごとに数ページを0・90・270度で読み比べ、確信度の平均が高い向きに揃える。"""
    cand = Path(work) / "orient"
    cand.mkdir(parents=True, exist_ok=True)
    out: Dict[str, int] = {p.pid: 0 for p in pages}
    res = lite.run([_reduced(p, 0, cand / f"{p.pid}_r0.png") for p in pages], cand / "cache_lite", progress)
    unsure: List[Page] = []
    for p in pages:
        if not _quality_ok(res.get(f"{p.pid}_r0", [])):
            unsure.append(p)
    if not unsure:
        return out
    eng = koten if (koten is not None and koten.available()) else lite
    by_file: Dict[str, List[Page]] = {}
    for p in unsure:
        by_file.setdefault(p.file, []).append(p)
    scores_dbg: Dict[str, Dict[int, float]] = {}
    for f, ps in by_file.items():
        samples = ps[:3]
        imgs = [(p, d, _reduced(p, d, cand / f"{p.pid}_r{d}.png")) for p in samples for d in (0, 90, 270)]
        r2 = eng.run([i for _, _, i in imgs], cand / ("cache_" + eng.key), progress)
        agg = {0: 0.0, 90: 0.0, 270: 0.0}
        for p, d, i in imgs:
            m = _mean_conf(r2.get(i.stem, []))
            agg[d] += m
            scores_dbg.setdefault(p.pid, {})[d] = round(m, 3)
        best = max(agg, key=lambda k: agg[k])
        if best != 0 and agg[best] < agg[0] + 0.03 * len(samples):
            best = 0
        for p in ps:
            out[p.pid] = best
    detect_rotations.last_scores = scores_dbg  # type: ignore[attr-defined]
    return out
