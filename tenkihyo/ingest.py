# -*- coding: utf-8 -*-
"""PDF・画像を1ページずつの画像(PNG)にして取り込む。"""
import hashlib
import shutil
from pathlib import Path
from typing import Callable, List, Optional

from PIL import Image, ImageOps

from .model import Page

Image.MAX_IMAGE_PIXELS = None
IMG_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
PDF_EXT = {".pdf"}


def list_inputs(paths) -> List[Path]:
    """ファイルとフォルダの混在を、取り込める画像・PDFの一覧にする。"""
    out: List[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            for q in sorted(p.rglob("*")):
                if q.suffix.lower() in IMG_EXT | PDF_EXT:
                    out.append(q)
        elif p.suffix.lower() in IMG_EXT | PDF_EXT:
            out.append(p)
    return out


def _pdf_pages(path: Path, max_dpi: int):
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c
    pdf = pdfium.PdfDocument(str(path))
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            w_pt, h_pt = page.get_size()
            dpi_est, best_area = 0, 0
            try:
                for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
                    px_w, px_h = obj.get_px_size()
                    try:
                        if obj.get_metadata().bits_per_pixel < 8:   # 1ビットの塗り(マスク)は除く
                            continue
                    except Exception:
                        pass
                    if px_w * px_h > best_area:          # 一番大きい画像(本体)の解像度をとる
                        best_area = px_w * px_h
                        dpi_est = int(max(px_w / (w_pt / 72.0), px_h / (h_pt / 72.0)))
            except Exception:
                pass
            dpi = min(max(dpi_est or 200, 150), max_dpi)
            bmp = page.render(scale=dpi / 72.0)
            yield i + 1, bmp.to_pil().convert("RGB"), dpi_est or dpi
    finally:
        pdf.close()


def _file_hash(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:10]


def file_tag(path) -> str:
    return _file_hash(Path(path))


def ingest(paths, work_dir: Path, max_dpi: int = 300,
           progress: Optional[Callable[[int, int, str], None]] = None,
           start: int = 0, skip_tags=()) -> List[Page]:
    """取り込み。work_dir/pages に PNG を作り、Page の一覧を返す。"""
    pages_dir = Path(work_dir) / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    files = list_inputs(paths)
    pages: List[Page] = []
    n = start
    for fi, f in enumerate(files):
        if progress:
            progress(fi, len(files), f"取り込み中: {f.name}")
        tag = _file_hash(f)
        if tag in skip_tags:                 # 読み込み済みのファイルは飛ばす
            continue
        if f.suffix.lower() in PDF_EXT:
            gen = _pdf_pages(f, max_dpi)
        else:
            im = Image.open(f)
            im = ImageOps.exif_transpose(im).convert("RGB")
            dpi = int((im.info.get("dpi") or (0,))[0] or 0)
            gen = [(1, im, dpi)]
        for idx, im, dpi in gen:
            n += 1
            pid = f"p{n:04d}"
            out = pages_dir / f"{pid}_{tag}.png"
            long_edge = max(im.size)
            if long_edge > 5200:                         # 大きすぎる画像は縮小
                r = 5200.0 / long_edge
                im = im.resize((int(im.size[0] * r), int(im.size[1] * r)), Image.LANCZOS)
            im.save(out)
            pages.append(Page(pid=pid, file=str(f), index=idx, image=str(out), dpi=dpi))
    if progress:
        progress(len(files), len(files), "取り込み完了")
    return pages


def rotate_page(page: Page, degrees_cw: int) -> None:
    """ページ画像を時計回りに回転して保存し直す。"""
    d = degrees_cw % 360
    if d == 0:
        return
    im = Image.open(page.image)
    im = im.rotate(-d, expand=True)
    im.save(page.image)
    page.rotation = (page.rotation + d) % 360


def is_low_dpi(page: Page, threshold: int = 200) -> bool:
    return 0 < page.dpi < threshold
