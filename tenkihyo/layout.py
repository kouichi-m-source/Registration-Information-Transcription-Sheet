# -*- coding: utf-8 -*-
"""旧登記簿・土地台帳の「マス」(罫線で囲まれた1記載の範囲)を見つける。

  ・見開きなら、中央の縦罫線で左右に分ける
  ・各ページの中で、長い横罫線で「段」に分ける(甲部は3段。表題部は縦長の1段)
  ・段の中を縦罫線で区切ったものが1マス。マスは右から左の順に並べる
結果は画像の座標(元画像のピクセル)で返す。見つからなければ空のリスト(呼び出し側が従来の方法に戻る)。"""
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class Cell:
    box: Tuple[int, int, int, int]      # x0, y0, x1, y1
    half: int                            # 0=右のページ(先に読む) 1=左のページ。見開きでなければ 0
    tier: int                            # 段(上から0,1,2...)
    col: int                             # 段の中で右から数えた番号(0,1,2...)
    ink: float = 0.0                     # マスの中の黒い部分の割合(文字・印の量の目安)


def _merge(vals, tol):
    vals = sorted(vals)
    out = []
    for v in vals:
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


class _Geo:
    """罫線の検出結果(縮小した画像の座標)。"""
    def __init__(self):
        self.ok = False
        self.sc = 1.0
        self.W = self.H = 0
        self.bw = None
        self.hsegs = []
        self.vsegs = []
        self.halves = []         # [(x0, x1)] 右ページ→左ページ
        self.center = None
        self.top = self.bot = 0


def _analyze(image_path: str) -> _Geo:
    geo = _Geo()
    try:
        import cv2
    except Exception:
        return geo
    g = cv2.imread(image_path, cv2.IMREAD_GRAYSCALE)
    if g is None:
        return geo
    H0, W0 = g.shape
    sc = 1500.0 / max(H0, W0) if max(H0, W0) > 1500 else 1.0
    if sc < 1:
        g = cv2.resize(g, (int(W0 * sc), int(H0 * sc)), interpolation=cv2.INTER_AREA)
    H, W = g.shape
    bw = cv2.adaptiveThreshold(g, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12)
    kh = cv2.getStructuringElement(cv2.MORPH_RECT, (max(25, W // 12), 1))
    kv = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(25, H // 12)))
    hz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, kh)
    vt = cv2.morphologyEx(bw, cv2.MORPH_OPEN, kv)

    def comps(mask):
        n, _, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
        return [tuple(int(v) for v in st[i][:4]) for i in range(1, n)]      # x, y, w, h

    geo.sc, geo.W, geo.H, geo.bw = sc, W, H, bw
    geo.hsegs = [s for s in comps(hz) if s[2] >= W * 0.1]
    geo.vsegs = [s for s in comps(vt) if s[3] >= H * 0.1]
    if len(geo.vsegs) < 3:
        return geo
    # 紙の余白(白い部分)は高さに数えない: 罫線のある範囲を紙の高さとみなす
    allsegs = geo.hsegs + geo.vsegs
    geo.top = min(s[1] for s in allsegs)
    geo.bot = max(s[1] + s[3] for s in allsegs)
    He = max(1, geo.bot - geo.top)
    cands = [(x + w / 2, h) for x, y, w, h in geo.vsegs if 0.38 * W <= x + w / 2 <= 0.62 * W and h >= 0.55 * He]
    if cands:
        geo.center = max(cands, key=lambda c: c[1])[0]
        geo.halves = [(geo.center, W), (0, geo.center)]
    else:
        geo.halves = [(0, W)]
    geo.ok = True
    return geo


def half_ranges(image_path: str, geo: Optional[_Geo] = None) -> List[Tuple[int, int]]:
    """見開きの各ページの横の範囲(元画像の座標)。右ページ→左ページの順。見つからなければ空。"""
    geo = geo or _analyze(image_path)
    if not geo.ok:
        return []
    inv = 1.0 / geo.sc
    return [(int(a * inv), int(b * inv)) for a, b in geo.halves]


def find_cells(image_path: str, single_tier=(), geo: Optional[_Geo] = None) -> List[Cell]:
    """マスの一覧(読む順)。single_tier に入れた番号のページは、段に分けず縦長の1段として扱う(表題部)。"""
    geo = geo or _analyze(image_path)
    if not geo.ok:
        return []
    W, H, bw = geo.W, geo.H, geo.bw
    He = max(1, geo.bot - geo.top)
    inv = 1.0 / geo.sc
    cells: List[Cell] = []
    for hi, (hx0, hx1) in enumerate(geo.halves):
        hw = hx1 - hx0
        hs = [s for s in geo.hsegs if min(s[0] + s[2], hx1) - max(s[0], hx0) >= hw * 0.55]   # 見開き全体にまたがる罫線も数える
        vs = [s for s in geo.vsegs if hx0 + 4 < s[0] + s[2] / 2 < hx1 - 4
              and not (geo.center and abs(s[0] + s[2] / 2 - geo.center) < 6)]
        if not vs:
            continue
        ys = _merge([s[1] + s[3] / 2 for s in hs], 10)
        if len(ys) < 2:
            ys = [min(s[1] for s in vs), max(s[1] + s[3] for s in vs)]
        else:
            # 一番下の段の下の罫線が短く検出されないことがある: 縦罫線の端まで段を延ばす
            vb = max(s[1] + s[3] for s in vs)
            if vb - ys[-1] >= 0.1 * He:
                ys.append(vb)
        tiers = [(ys[i], ys[i + 1]) for i in range(len(ys) - 1) if ys[i + 1] - ys[i] >= 0.1 * He]
        if not tiers:
            continue
        if hi in single_tier:
            tiers = [(tiers[0][0], tiers[-1][1])]
        for ti, (ty0, ty1) in enumerate(tiers):
            th = ty1 - ty0
            xs = [x + w / 2 for x, y, w, h in vs if min(ty1, y + h) - max(ty0, y) >= 0.55 * th]
            xs = sorted(_merge(xs + [hx0, hx1], 10), reverse=True)           # 右から左
            for ci in range(len(xs) - 1):
                x1, x0 = xs[ci], xs[ci + 1]
                if x1 - x0 < max(18, 0.025 * W):
                    continue
                sub = bw[int(ty0) + 3:int(ty1) - 3, int(x0) + 3:int(x1) - 3]
                ink = float((sub > 0).mean()) if sub.size else 0.0
                cells.append(Cell(box=(int(x0 * inv), int(ty0 * inv), int(x1 * inv), int(ty1 * inv)),
                                  half=hi, tier=ti, col=ci, ink=ink))
    return cells
