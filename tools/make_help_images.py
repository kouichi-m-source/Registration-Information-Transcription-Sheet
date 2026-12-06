# -*- coding: utf-8 -*-
"""ヘルプ用の図を作る(開発用)。架空のデータ(地番 123-4、サンプル株式会社 など)だけを使い、
実際の画面を撮影して番号を重ねる。使い方: xvfb-run -a python tools/make_help_images.py"""
import os
import runpy
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "assets" / "help"
OUT.mkdir(parents=True, exist_ok=True)

from PIL import Image, ImageDraw, ImageFont, ImageGrab

FONT = "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf"
if not os.path.exists(FONT):
    FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"


def font(sz):
    return ImageFont.truetype(FONT, sz)


NAVY, BLUE, GRAY = "#1F3A5F", "#2E75B6", "#555555"


# ------------------------------------------------------------------ 架空の用紙
def dummy_page(path):
    W, H = 1000, 1400
    im = Image.new("RGB", (W, H), "#FDFDF8")
    d = ImageDraw.Draw(im)
    d.text((40, 30), "サンプル県サンプル市サンプル区サンプル町1丁目123-4", font=font(26), fill="#222")
    d.text((780, 30), "全部事項証明書(土地)", font=font(24), fill="#222")
    d.rectangle((40, 90, 960, 560), outline="#333", width=2)
    d.text((60, 100), "表題部(土地の表示)", font=font(24), fill="#222")
    d.text((60, 160), "所在  サンプル市サンプル区サンプル町一丁目", font=font(22), fill="#222")
    for x, t in ((60, "①地番"), (240, "②地目"), (420, "③地積㎡"), (640, "原因及びその日付")):
        d.text((x, 230), t, font=font(20), fill="#222")
    d.line((40, 265, 960, 265), fill="#333", width=2)
    rows = [("123番4", "雑種地", "980", "不詳"), ("", "宅地", "980 81", "②③昭和45年11月20日地目変更"),
            ("", "", "", "[昭和45年12月3日]")]
    y = 285
    for a, b, c, e in rows:
        for x, t in ((60, a), (240, b), (500, c), (640, e)):
            d.text((x, y), t, font=font(22), fill="#222")
        y += 60
    d.rectangle((40, 600, 960, 1300), outline="#333", width=2)
    d.text((60, 610), "権利部(甲区)(所有権に関する事項)", font=font(24), fill="#222")
    d.line((40, 660, 960, 660), fill="#333", width=2)
    for x, t in ((50, "順位番号"), (200, "登記の目的"), (460, "受付年月日・受付番号"), (700, "権利者その他の事項")):
        d.text((x, 670), t, font=font(18), fill="#222")
    d.line((40, 705, 960, 705), fill="#333", width=2)
    items = [(720, "1", "所有権移転", "昭和45年11月13日", "原因 昭和45年10月26日交換", "所有者 サンプル県サンプル市", "サンプル株式会社"),
             (860, "2", "所有権移転", "昭和57年7月19日", "原因 昭和57年7月15日売買", "所有者 サンプル県サンプル市", "見本商事株式会社"),
             (1000, "付記1号", "1番登記名義人名称変更", "令和7年11月19日", "原因 平成13年4月1日商号変更", "商号 サンプル製作株式会社", ""),
             (1140, "3", "1番登記抹消", "令和8年6月17日", "原因 令和8年6月17日消滅", "", "")]
    boxes = []
    for y, no, a, b, c, e, f in items:
        d.text((55, y), no, font=font(20), fill="#222")
        d.text((200, y), a, font=font(20), fill="#222")
        d.text((460, y), b, font=font(20), fill="#222")
        d.text((700, y), c, font=font(18), fill="#222")
        d.text((700, y + 30), e, font=font(18), fill="#222")
        d.text((720, y + 60), f, font=font(18), fill="#222")
        d.line((40, y + 125, 960, y + 125), fill="#999", width=1)
        boxes.append((45, y - 8, 955, y + 120))
    im.save(path)
    return boxes


# ------------------------------------------------------------------ 撮影
def circle(d, xy, n, r=15, fill="#D9480F"):
    x, y = xy
    d.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline="white", width=2)
    f = font(19)
    w = d.textlength(str(n), font=f)
    d.text((x - w / 2, y - 11), str(n), font=f, fill="white")


def main():
    tmp = Path(tempfile.mkdtemp())
    ns = runpy.run_path(str(ROOT / "tenkihyo_app.pyw"), run_name="helpimg")
    App = ns["App"]
    from tenkihyo.model import DOC_GENBO, Page, Parcel, Row
    from tenkihyo.project import Project
    from tenkihyo.dictionary import Dictionary
    from tenkihyo import aiset

    global ns_viewer
    ns_viewer = ns["Viewer"]
    app = App()
    app.pj = Project(app.settings, work=tmp / "work")
    pj = app.pj
    pj.dic = Dictionary(tmp / "dict" / "words.csv")     # 利用者の辞書には触らない
    pj.discard_work()
    (pj.work / "pages").mkdir(parents=True, exist_ok=True)
    img = str(pj.work / "pages" / "p0001_sample.png")
    boxes = dummy_page(img)
    pj.pages = [Page(pid="p0001", file="サンプル証明書.pdf", index=1, image=img, doc_type=DOC_GENBO,
                     section="表題部・甲区", parcel="123-4")]

    def R(rid, date, conf, box, order="", approved=False, flags=(), **kw):
        r = Row(date=date, conf=conf, page="p0001", box=box, approved=approved, rid=rid, source="現行 p0001",
                flags=list(flags), meta={"order": order}, **kw)
        return r
    rows = [
        R(1, "S45.9.11", "高", (45, 280, 955, 340), order="1"),
        R(2, "S45.11.20", "高", (45, 340, 955, 400), order="2", chimoku="宅地"),
        R(3, "S45.11.13", "高", boxes[0], order="1", owner="サンプル株式会社"),
        R(4, "S57.7.19", "中", boxes[1], order="2", owner="見本商事株式会社",
          flags=["「株式会社」の「式」が欠けていたため補正。資料で確認"]),
        R(5, "R7.11.19", "低", boxes[2], order="", hyoji="サンプル製作株式会社",
          flags=["順位番号を読み取れない(「-」)。推定: 3番", "受付年月日が複数あります。別の記載が混ざっている可能性"]),
        R(6, "R8.6.17", "高", boxes[3], order="3", approved=True, note="1番登記抹消"),
    ]
    pj.parcels = {"123-4": Parcel(number="123-4", rows=rows, pages=["p0001"]),
                  "456-7": Parcel(number="456-7", rows=[R(7, "S30.", "低", boxes[1], owner="見本興業株式会社",
                                                           flags=["確度が低い行"])], pages=["p0001"]),
                  "(地番不明)": Parcel(number="(地番不明)", rows=[R(8, "M31.", "低", boxes[0], owner="",
                                                              flags=["地番を読み取れないページ"])], pages=["p0001"])}
    pj.spots = [aiset.Spot(1, "p0001", [45, 90, 955, 560], "123-4", 0, "マスごとの切り出し(手書き・崩し字で機械が読めない)", ""),
                aiset.Spot(2, "p0001", [45, 1000, 955, 1130], "123-4", 0, "信頼度の低い行の塊", "")]
    for pc in pj.parcels.values():
        pc.address = "サンプル県サンプル市サンプル区サンプル町1丁目"
    app.cur_parcel = "123-4"
    app._fill_parcels()
    app.plist.selection_set(0)
    app._select_parcel()
    app.tree.selection_set("3")
    app.update()
    app.update()
    app.update_idletasks()
    # 画像が出るまで少し待つ
    for _ in range(5):
        app.update()
    # ---- 全体
    x, y, w, h = app.winfo_rootx(), app.winfo_rooty(), app.winfo_width(), app.winfo_height()
    shot = ImageGrab.grab(bbox=(x, y - 30 if y > 30 else 0, x + w, y + h)).convert("RGB")
    shot.save(tmp / "main_raw.png")
    shot.save(OUT / "main_plain.png")
    # ---- メニュー
    fm = app.nametowidget(app.nametowidget(app["menu"]).entrycget(1, "menu")) if False else None
    bar = app.nametowidget(app["menu"])
    idx = [i for i in range(bar.index("end") + 1) if bar.type(i) == "cascade"]
    sub = {bar.entrycget(i, "label"): app.nametowidget(bar.entrycget(i, "menu")) for i in idx}
    m = sub["ファイル"]
    m.post(x + 4, y + 2)
    app.update()
    mw, mh = m.winfo_reqwidth(), m.winfo_reqheight()
    ImageGrab.grab(bbox=(x, y, x + max(mw + 40, 420), y + mh + 40)).save(OUT / "menu_file.png")
    m.unpost()
    app.update()
    # ---- 編集ウィンドウ
    app.tree.selection_set("5")
    app.update()
    before = set(app.winfo_children())
    app.after(100, lambda: None)
    app.edit_row()
    app.update()
    dlg = [c for c in app.winfo_children() if c not in before and c.winfo_class() == "Toplevel"][-1]
    dlg.geometry("+40+40")
    for _ in range(5):
        dlg.update()
    dx, dy, dw, dh = dlg.winfo_rootx(), dlg.winfo_rooty(), dlg.winfo_width(), dlg.winfo_height()
    ImageGrab.grab(bbox=(dx, dy, dx + dw, dy + dh)).save(OUT / "edit_plain.png")
    print("main", shot.size, "edit", (dw, dh))
    dlg.destroy()
    app.tree.selection_set("5")
    part_shots(app, img, boxes)
    app.destroy()
    shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 部分の撮影(画面の部品の位置から番号を付ける)
RED = "#C0392B"


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


def find(root, text):
    """表示名で部品を探す(丸いボタン、ttk のボタン・チェック)。"""
    for w in walk(root):
        if getattr(w, "text", None) == text:
            return w
        try:
            if str(w.cget("text")) == text:
                return w
        except Exception:
            pass
    raise LookupError(text)


def rect(*widgets):
    return (min(w.winfo_rootx() for w in widgets), min(w.winfo_rooty() for w in widgets),
            max(w.winfo_rootx() + w.winfo_width() for w in widgets),
            max(w.winfo_rooty() + w.winfo_height() for w in widgets))


def pump(app, sec=0.5):
    end = time.time() + sec
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def grab(app, name, area, marks=()):
    """area と marks の矩形は画面上の座標。marks: (番号, 矩形, 番号の位置 l r t b tl tr)"""
    pump(app)
    x0, y0, x1, y1 = [int(v) for v in area]
    im = ImageGrab.grab(bbox=(x0, y0, x1, y1)).convert("RGB")
    d = ImageDraw.Draw(im)
    W, H = im.size
    for n, r, pos in marks:
        a, b = max(1, r[0] - x0 - 3), max(1, r[1] - y0 - 3)
        c, e = min(W - 2, r[2] - x0 + 3), min(H - 2, r[3] - y0 + 3)
        d.rounded_rectangle((a, b, c, e), radius=7, outline=RED, width=3)
        mx, my = (a + c) / 2, (b + e) / 2
        cx, cy = {"l": (a - 14, my), "r": (c + 14, my), "t": (mx, b - 14), "b": (mx, e + 14),
                  "tl": (a, b), "tr": (c, b)}[pos]
        circle(d, (min(max(cx, 15), W - 16), min(max(cy, 15), H - 16)), n, r=14, fill=RED)
    im.save(OUT / f"{name}.png")


def window_area(win):
    return rect(win)


def part_shots(app, img, boxes):
    """手順の説明に使う部分図。main() の架空データのまま撮る。"""
    from tkinter import ttk
    from tenkihyo.dialogs import AiPreview, DictionaryWindow, register_glyph
    from tenkihyo.widgets import Card, DropButton
    import tkinter as tk

    def new_toplevels(before, root=app):
        return [c for c in root.winfo_children() if c not in before and c.winfo_class() == "Toplevel"]

    def top(win, w=None, h=None):
        if w:
            win.geometry(f"{w}x{h}+30+30")
        else:
            win.geometry("+30+30")
        win.lift()
        pump(app, 0.8)

    ax, ay = app.winfo_rootx(), app.winfo_rooty()
    # 読み取るボタンと選択肢
    read = find(app, "読み取る ▾")
    read._watch = lambda: None          # 撮る間は、選択肢を閉じない
    read.open()
    pump(app)
    pop = rect(read.pop)
    grab(app, "read_menu", (ax, ay, ax + 640, pop[3] + 14), [(1, rect(read), "tl"), (2, pop, "r")])
    read.close()
    # AI相談・出力のボタン
    ai, xl = find(app, "AI相談 ▾"), find(app, "転記表Excel出力")
    ai._watch = lambda: None
    ai.open()
    pump(app)
    pop = rect(ai.pop)
    grab(app, "ai_menu", (ax, ay, ax + 640, pop[3] + 14), [(1, rect(ai), "tl"), (2, pop, "r")])
    ai.close()
    grab(app, "export_button", (ax, ay, ax + 640, rect(xl)[3] + 14), [(1, rect(xl), "r")])
    # 地番の一覧と所在
    size = app.geometry().split("+")[0]
    app.geometry("1420x500")
    pump(app, 0.8)
    cards = [w for w in walk(app) if isinstance(w, Card)]
    fix = find(app, "地番を修正…")
    c = rect(cards[0])
    grab(app, "parcel", c, [(1, rect(app.plist), "r"), (2, rect(app.addr), "tr"), (3, rect(fix), "tr")])
    app.geometry(size)
    pump(app, 0.8)
    # 転記表の行
    m = rect(cards[1])
    grab(app, "rows", (m[0], m[1], min(m[2], m[0] + 900), m[3]), [
        (1, rect(find(app, "修正する(ダブルクリック)")), "tr"), (2, rect(find(app, "行を追加")), "tr"),
        (3, rect(find(app, "選んだ行を削除(Delete)")), "tr"), (4, rect(find(app, "削除した行を見る/戻す")), "tr")])
    # 未読領域
    app._fill_spots()
    cards[1].select("unread")
    pump(app)
    app.stree.selection_set(app.stree.get_children()[0])
    pump(app)
    m = rect(cards[1])
    grab(app, "unread", (m[0], m[1], min(m[2], m[0] + 900), m[3]), [
        (1, rect(find(app, "ここから行を追加")), "tr"), (2, rect(find(app, "この箇所は不要(一覧から外す)")), "tr"),
        (3, rect(find(app, "文字を囲んで辞書に登録")), "r")])
    cards[1].select("rows")
    # ページ一覧
    before = set(app.winfo_children())
    app.pages_dialog()
    dlg = new_toplevels(before)[-1]
    [w for w in walk(dlg) if isinstance(w, ttk.Treeview)][0].configure(height=5)
    top(dlg)
    grab(app, "pages", window_area(dlg), [(1, rect(find(dlg, "選んだページに反映して再解析")), "t")])
    dlg.destroy()
    # AI相談セットの確認画面
    before = set(app.winfo_children())
    app.make_sets()
    pv = [w for w in new_toplevels(before) if isinstance(w, AiPreview)][0]
    top(pv, 1040, 700)
    checks = [w for w in walk(pv) if isinstance(w, ttk.Checkbutton)]
    grab(app, "preview", window_area(pv), [
        (1, rect(checks[0]), "r"), (2, rect(pv.text), "tr"), (3, rect(pv.ok), "tr")])
    pv.destroy()
    # 拡大ビューアで文字を囲む → 登録
    viewer = ns_viewer(app, img, None, "サンプル証明書.pdf 1頁", pick=True)
    top(viewer, 900, 600)
    viewer.set_scale(1.0)
    viewer.cv.xview_moveto(0.15)
    viewer.cv.yview_moveto(0.5)
    pump(app)
    owner = (718, 776, 905, 808)          # 架空の用紙の「サンプル株式会社」

    def event(x, y):
        e = tk.Event()
        e.x = int(x * viewer.scale - viewer.cv.canvasx(0))
        e.y = int(y * viewer.scale - viewer.cv.canvasy(0))
        return e
    viewer._press(event(owner[0], owner[1]))
    viewer._drag(event(owner[2], owner[3]))
    pump(app)
    vx, vy = viewer.cv.winfo_rootx(), viewer.cv.winfo_rooty()
    sel = (vx + event(owner[0], owner[1]).x, vy + event(owner[0], owner[1]).y,
           vx + event(owner[2], owner[3]).x, vy + event(owner[2], owner[3]).y)
    grab(app, "glyph_pick", window_area(viewer), [
        (1, rect(find(viewer, "文字を囲んで辞書に登録")), "r"), (2, sel, "r")])
    viewer.destroy()
    crop = Image.open(img).crop(owner)
    before = set(app.winfo_children())
    register_glyph(app, app.pj.dic, crop, "サンプル証明書.pdf 1頁")
    reg = new_toplevels(before)[-1]
    top(reg)
    entry = [w for w in walk(reg) if isinstance(w, ttk.Entry)][0]
    entry.insert(0, "サンプル株式会社")
    grab(app, "glyph_register", window_area(reg), [(1, rect(entry), "r"), (2, rect(find(reg, "登録")), "r")])
    reg.destroy()
    app.pj.dic.add_glyph(crop, "サンプル株式会社", "サンプル証明書.pdf 1頁")
    # 修正の画面に出る候補
    app.tree.selection_set("3")
    before = set(app.winfo_children())
    app.edit_row()
    ed = new_toplevels(before)[-1]
    top(ed)
    pump(app, 1.5)
    cand = [w for w in walk(ed) if isinstance(w, ttk.Button) and str(w.cget("image"))]
    if not cand:
        raise SystemExit("似た画像の候補が出ません")
    grab(app, "glyph_candidate", window_area(ed), [(1, rect(cand[0]), "r")])
    ed.destroy()
    # 辞書の一覧
    app.pj.dic.learn("name", "見木", "見本", "サンプル証明書.pdf 1頁")
    dw = DictionaryWindow(app, app.pj.dic)
    top(dw, 900, 460)
    dw.nb.select(1)
    pump(app)
    grab(app, "dictionary", window_area(dw), [
        (1, rect(find(dw, "選んだ項目を修正…")), "t"), (2, rect(find(dw, "選んだ項目を削除")), "t")])
    dw.destroy()


# ------------------------------------------------------------------ 注釈と図
MAIN_MARKS = [(236, 13), (112, 66), (885, 52), (1318, 52), (88, 748), (60, 300),
              (520, 94), (1180, 91), (580, 245), (200, 600), (960, 600)]
def annotate():
    im = Image.open(OUT / "main_plain.png").convert("RGB")
    d = ImageDraw.Draw(im)
    for n, xy in enumerate(MAIN_MARKS, start=1):
        circle(d, xy, n)
    im.save(OUT / "main.png")
    im = Image.open(OUT / "edit_plain.png").convert("RGB")
    d = ImageDraw.Draw(im)
    for n, xy in enumerate([(20, 85), (178, 173), (20, 258), (20, 360), (408, 461), (690, 425)], start=1):
        circle(d, xy, n)
    im.save(OUT / "edit.png")


def box(d, xy, text, fill, fg="white", sz=22):
    d.rounded_rectangle(xy, radius=12, fill=fill)
    f = font(sz)
    lines = text.split("\n")
    th = sum(sz + 6 for _ in lines)
    y = (xy[1] + xy[3]) / 2 - th / 2
    for ln in lines:
        w = d.textlength(ln, font=f)
        d.text(((xy[0] + xy[2]) / 2 - w / 2, y), ln, font=f, fill=fg)
        y += sz + 6


def arrow(d, a, b, color=GRAY):
    d.line((a, b), fill=color, width=4)
    import math
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    for da in (2.6, -2.6):
        d.line((b, (b[0] + 16 * math.cos(ang + da), b[1] + 16 * math.sin(ang + da))), fill=color, width=4)


def flow(name, title, steps, note=None, w=1100, h=260):
    im = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(im)
    d.text((20, 14), title, font=font(26), fill=NAVY)
    n = len(steps)
    bw, gap = (w - 40 - 40 * (n - 1)) // n, 40
    x = 20
    for i, (t, col) in enumerate(steps):
        box(d, (x, 80, x + bw, 190), t, col, sz=21)
        if i < n - 1:
            arrow(d, (x + bw + 4, 135), (x + bw + gap - 4, 135))
        x += bw + gap
    if note:
        d.text((20, 210), note, font=font(19), fill=GRAY)
    im.save(OUT / name)


def diagrams():
    flow("flow_all.png", "全体の流れ",
         [("1 資料を\n読み込む", BLUE), ("2 画面で確認・\n修正する", BLUE), ("3 読めない所を\n補う", BLUE), ("4 Excelに\n出力する", NAVY)],
         "上のボタン: 読み取る / (画面で確認) / AI相談・未読領域・手入力 / 転記表Excel出力")
    flow("flow_ai.png", "AIに相談する流れ",
         [("出す\nAI相談セットを出力", BLUE), ("渡す\nimages.png を添付\nprompt の文章を貼る", "#6B7F99"),
          ("AIが回答\n(【1】【2】…)", "#8A6D3B"), ("取り込む\nAIの回答を取り込む", NAVY)],
         "AIの回答は確度「中」まで。画像と見比べて、編集ウィンドウで「高」を選んで保存すると確定します。", h=270)
    flow("flow_save.png", "保存と再開の流れ",
         [("作業する", BLUE), ("ファイル →\n上書き保存", "#6B7F99"), ("アプリを閉じる\n(保存しないと消える)", "#8A6D3B"),
          ("次回: ファイル →\n開く", NAVY)],
         "保存ファイル(.chiban)にはページ画像も入ります。元のPDFがなくても、続きから再開できます。", h=270)
    im = Image.new("RGB", (1000, 190), "white")
    d = ImageDraw.Draw(im)
    d.text((20, 14), "確度の色", font=font(26), fill=NAVY)
    for i, (t, bg, desc) in enumerate((("高", "#E2F0D9", "確認済み・信頼できる"), ("中", "#FFF2CC", "たぶん合っている"),
                                       ("低", "#F8CBAD", "必ず画像と照合"))):
        x = 20 + i * 320
        d.rounded_rectangle((x, 70, x + 300, 160), radius=10, fill=bg, outline="#999")
        d.text((x + 16, 82), t, font=font(34), fill="#222")
        d.text((x + 70, 100), desc, font=font(18), fill="#222")
    im.save(OUT / "conf_colors.png")


if __name__ == "__main__":
    main()
    annotate()
    diagrams()
    for f in OUT.glob("*_plain.png"):
        f.unlink()
