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
    # 紙の端(スキャンの黒い縁・綴じ穴の影)の線は罫線に数えない
    geo.hsegs = [s for s in comps(hz) if s[2] >= W * 0.1 and 0.02 * H < s[1] < 0.98 * H]
    geo.vsegs = [s for s in comps(vt) if s[3] >= H * 0.1 and 0.012 * W < s[0] < 0.988 * W]
    if len(geo.vsegs) < 3:
        return geo
    # 紙の余白(白い部分)は高さに数えない: 罫線のある範囲を紙の高さとみなす
    allsegs = geo.hsegs + geo.vsegs
    geo.top = min(s[1] for s in allsegs)
    geo.bot = max(s[1] + s[3] for s in allsegs)
    He = max(1, geo.bot - geo.top)
    cands = [(x + w / 2, h) for x, y, w, h in geo.vsegs if 0.38 * W <= x + w / 2 <= 0.62 * W and h >= 0.55 * He]
    if not cands:
        # 中央の縦罫線が見つからない: 横罫線が左右のページに分かれている(中央に切れ目がある)ことから探す
        cov = [0] * (W + 1)
        for x, y, w, h in geo.hsegs:
            if w >= 0.2 * W and 0.03 * H < y < 0.97 * H:          # 紙の端の黒い線は数えない
                for xx in range(max(0, x), min(W, x + w) + 1):
                    cov[xx] += 1
        lo, hi = int(0.4 * W), int(0.6 * W)
        best, cur = (0, None), None
        for xx in range(lo, hi + 1):
            if cov[xx] == 0:
                cur = cur or xx
                if xx - cur + 1 > best[0]:
                    best = (xx - cur + 1, cur)
            else:
                cur = None
        left_n = sum(1 for x, y, w, h in geo.hsegs if x + w < 0.5 * W + 20 and w >= 0.2 * W)
        right_n = sum(1 for x, y, w, h in geo.hsegs if x > 0.5 * W - 20 and w >= 0.2 * W)
        if best[0] >= 6 and left_n >= 2 and right_n >= 2:
            geo.center = best[1] + best[0] / 2
            geo.halves = [(geo.center, W), (0, geo.center)]
        else:
            geo.halves = [(0, W)]
    else:
        geo.center = max(cands, key=lambda c: c[1])[0]
        geo.halves = [(geo.center, W), (0, geo.center)]
    geo.ok = True
    return geo


def half_ranges(image_path: str, geo: Optional[_Geo] = None) -> List[Tuple[int, int]]:
    """見開きの各ページの横の範囲(元画像の座標)。右ページ→左ページの順。見つからなければ空。"""
    geo = geo or _analyze(image_path)
    if not geo.ok:
        return []
    inv = 1.0 / geo.sc
    return [(int(a * inv), int(b * inv)) for a, b in geo.halves]


def _vlines(geo: _Geo):
    """同じx位置に並ぶ縦罫線の断片をつなげた [(x, 合計の長さ)]。かすれて途切れた罫線も1本として数える。"""
    items = sorted((s[0] + s[2] / 2, s[3]) for s in geo.vsegs)
    out = []
    for x, h in items:
        if out and x - out[-1][0] <= 7:
            px, ph, n = out[-1]
            out[-1] = ((px * n + x) / (n + 1), ph + h, n + 1)
        else:
            out.append((x, h, 1))
    return [(x, h) for x, h, n in out]


def block_ranges(geo: _Geo):
    """各ページを、背の高い縦罫線でさらに区切った『ブロック』の範囲 [(x0, x1, half)](縮小画像の座標)。
    ふつうは半ページ=1ブロック。1ページを4つに分けた様式(乙・丙・丁・甲が横に並ぶ)は4ブロックになる。"""
    He = max(1, geo.bot - geo.top)
    vl = _vlines(geo)
    out = []
    for hi, (hx0, hx1) in enumerate(geo.halves):
        hw = hx1 - hx0
        # ブロックの境: 細い欄(順位番号欄, 幅が紙幅の1.2〜2.25%)を作る2本の背の高い縦罫線のうち、右側の線。
        # (列が並ぶ表題部の細い欄は、これより少し太いので境にならない)
        cuts = []
        for (xa, ha), (xb, hb) in zip(vl, vl[1:]):
            if 0.012 * geo.W <= xb - xa <= 0.0225 * geo.W and ha >= 0.5 * He and hb >= 0.7 * He \
                    and hx0 + 0.1 * hw < xb < hx1 - 0.1 * hw and not (geo.center and abs(xb - geo.center) < 8) \
                    and any(x2 - xb >= 0.08 * geo.W and x2 < 0.95 * geo.W and h2 >= 0.4 * He for x2, h2 in vl):
                cuts.append(xb)             # 右側に、まだ別の罫線がある(=ページの右の縁の細い欄ではない)
        edges = [hx0]
        for x in sorted(cuts):
            if x - edges[-1] >= 0.1 * hw:
                edges.append(x)
        if hx1 - edges[-1] < 0.1 * hw and len(edges) > 1:
            edges.pop()
        edges.append(hx1)
        for i in range(len(edges) - 1):
            out.append((edges[i], edges[i + 1], hi))
    return out


def find_cells(image_path: str, single_tier=(), geo: Optional[_Geo] = None) -> List[Cell]:
    """マスの一覧(読む順)。ブロック(半ページ、または背の高い縦罫線で分けた範囲)ごとに、
    長い横罫線で段に分け、縦罫線で列に分ける。右→左・上の段から順。"""
    geo = geo or _analyze(image_path)
    if not geo.ok:
        return []
    W, H, bw = geo.W, geo.H, geo.bw
    He = max(1, geo.bot - geo.top)
    inv = 1.0 / geo.sc
    cells: List[Cell] = []
    for bi, (hx0, hx1, hi) in enumerate(block_ranges(geo)):
        hw = hx1 - hx0
        vs = [s for s in geo.vsegs if hx0 + 4 < s[0] + s[2] / 2 < hx1 - 4
              and not (geo.center and abs(s[0] + s[2] / 2 - geo.center) < 6)]
        if not vs:
            continue
        # 表の枠: ブロックの中でいちばん長い横罫線の左端〜右端。枠の外(欄外)の縦線は使わない
        ov = [(s, min(s[0] + s[2], hx1) - max(s[0], hx0)) for s in geo.hsegs]
        ov = [(s, o) for s, o in ov if o > 0]
        if ov:
            L = max(o for s, o in ov)
            long_ = [s for s, o in ov if o >= 0.8 * L]
            fx0 = min(max(s[0], hx0) for s in long_)
            fx1 = max(min(s[0] + s[2], hx1) for s in long_)
            vs = [s for s in vs if fx0 - 10 <= s[0] + s[2] / 2 <= fx1 + 10]
            if not vs:
                continue
            hs = long_
        else:
            hs = []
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
        for ti, (ty0, ty1) in enumerate(tiers):
            th = ty1 - ty0
            xs = [x + w / 2 for x, y, w, h in vs if min(ty1, y + h) - max(ty0, y) >= 0.55 * th]
            # 罫線で囲まれた範囲だけをマスにする(紙の端・罫線の外側=欄外は含めない)。
            # 中央側と、ブロックを分ける縦罫線は境界に加える
            if geo.center:
                xs = xs + [hx0 if hi == 0 else hx1]
            for e in (hx0, hx1):
                if (not geo.halves or all(abs(e - h0) > 1 and abs(e - h1) > 1 for h0, h1 in geo.halves)):
                    xs.append(e)                                          # ブロックの境(ページの端ではない)
            xs = sorted(_merge(xs, 10), reverse=True)                        # 右から左
            for ci in range(len(xs) - 1):
                x1, x0 = xs[ci], xs[ci + 1]
                if x1 - x0 < max(18, 0.03 * W):          # 順位番号欄など細い欄は、マスに数えない
                    continue
                sub = bw[int(ty0) + 3:int(ty1) - 3, int(x0) + 3:int(x1) - 3]
                ink = float((sub > 0).mean()) if sub.size else 0.0
                cells.append(Cell(box=(int(x0 * inv), int(ty0 * inv), int(x1 * inv), int(ty1 * inv)),
                                  half=hi, tier=ti, col=ci, ink=ink))
    return cells


def table_rules(image_path: str, geo: Optional[_Geo] = None, min_frac: float = 0.55):
    """現行登記簿のような1枚物の表の、横罫線。戻り値: (frame_x0, frame_x1, [y, ...])  元画像の座標。
    表の幅の min_frac 以上ある横罫線だけを数える。見つからなければ None。"""
    geo = geo or _analyze(image_path)
    if geo.bw is None or not geo.hsegs:
        return None
    inv = 1.0 / geo.sc
    wmax = max(s[2] for s in geo.hsegs)
    segs = [s for s in geo.hsegs if s[2] >= wmax * min_frac]
    if not segs:
        return None
    xs0 = sorted(s[0] for s in segs)
    xs1 = sorted(s[0] + s[2] for s in segs)
    fx0, fx1 = xs0[len(xs0) // 2], xs1[len(xs1) // 2]
    ys = sorted(_merge([s[1] + s[3] / 2 for s in segs], 6))
    return int(fx0 * inv), int(fx1 * inv), [int(y * inv) for y in ys]
