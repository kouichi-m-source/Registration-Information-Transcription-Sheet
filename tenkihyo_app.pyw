# -*- coding: utf-8 -*-
"""転記表作成アプリ(GUI)。資料を追加 → 読み取り → 確認 → AI相談セット → 転記表Excel。"""
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path

APP = Path(__file__).resolve().parent
sys.path.insert(0, str(APP))

import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

from tenkihyo.config import DATA_DIR, Settings, ensure_dirs
from tenkihyo.dialogs import AiPreview, DictionaryWindow, register_glyph
from tenkihyo.dictionary import find_similar
from tenkihyo.helptext import TOPICS
from tenkihyo.model import COLS, COL_KEYS, DOC_TYPES
from tenkihyo.project import Project
from tenkihyo.widgets import BusyBar, Card, DropButton, RoundButton

ensure_dirs()
LOG = DATA_DIR / "logs" / "error.log"
CONF_BG = {"高": "#E2F0D9", "中": "#FFF2CC", "低": "#F8CBAD"}


def log_exc():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(traceback.format_exc() + "\n")


def open_folder(path):
    try:
        if sys.platform == "win32":
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# ====================================================================== 拡大ビューア
class Viewer(tk.Toplevel):
    """用紙全体を拡大・縮小・ドラッグ移動して見る。赤枠=該当箇所。"""

    def __init__(self, master, image_path, box=None, title="用紙全体", pick=False):
        super().__init__(master)
        self.app = master if isinstance(master, App) else master.master
        self.source = title
        self.title(title)
        self.geometry("1100x800")
        self.im = Image.open(image_path).convert("RGB")
        self.box = box
        bar = ttk.Frame(self)
        bar.pack(fill="x")
        for t, f in (("拡大 ＋", lambda: self.zoom(1.25)), ("縮小 －", lambda: self.zoom(0.8)),
                     ("全体を表示", self.fit), ("等倍(100%)", lambda: self.set_scale(1.0)),
                     ("該当箇所へ", self.goto_box)):
            ttk.Button(bar, text=t, command=f).pack(side="left", padx=2, pady=3)
        self.picking = tk.BooleanVar(self, pick)
        ttk.Checkbutton(bar, text="文字を囲んで辞書に登録", variable=self.picking, style="Toolbutton",
                        command=self._pick_mode).pack(side="left", padx=10)
        self.lab = ttk.Label(bar, text="")
        self.lab.pack(side="left", padx=10)
        fr = ttk.Frame(self)
        fr.pack(fill="both", expand=True)
        self.cv = tk.Canvas(fr, bg="#444", highlightthickness=0)
        sx = ttk.Scrollbar(fr, orient="horizontal", command=self.cv.xview)
        sy = ttk.Scrollbar(fr, orient="vertical", command=self.cv.yview)
        self.cv.configure(xscrollcommand=sx.set, yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        sx.pack(side="bottom", fill="x")
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<ButtonPress-1>", self._press)
        self.cv.bind("<B1-Motion>", self._drag)
        self.cv.bind("<ButtonRelease-1>", self._release)
        self._start = None
        self._pick_mode()
        self.cv.bind("<MouseWheel>", lambda e: self.zoom(1.15 if e.delta > 0 else 1 / 1.15))
        self.cv.bind("<Button-4>", lambda e: self.zoom(1.15))
        self.cv.bind("<Button-5>", lambda e: self.zoom(1 / 1.15))
        self.scale = 1.0
        self.after(100, self.fit)

    def _pick_mode(self):
        self.cv.configure(cursor="crosshair" if self.picking.get() else "")

    def _press(self, e):
        if self.picking.get():
            self._start = (self.cv.canvasx(e.x), self.cv.canvasy(e.y))
        else:
            self.cv.scan_mark(e.x, e.y)

    def _drag(self, e):
        if not self.picking.get():
            self.cv.scan_dragto(e.x, e.y, gain=1)
        elif self._start:
            self.cv.delete("pick")
            self.cv.create_rectangle(*self._start, self.cv.canvasx(e.x), self.cv.canvasy(e.y),
                                     outline="#1F6FEB", width=2, tags="pick")

    def _release(self, e):
        if not (self.picking.get() and self._start):
            return
        (ax, ay), bx, by = self._start, self.cv.canvasx(e.x), self.cv.canvasy(e.y)
        self._start = None
        W, H = self.im.size
        x0, x1 = sorted((ax / self.scale, bx / self.scale))
        y0, y1 = sorted((ay / self.scale, by / self.scale))
        box = (max(0, int(x0)), max(0, int(y0)), min(W, int(x1)), min(H, int(y1)))
        w, h = box[2] - box[0], box[3] - box[1]
        if w < 8 or h < 8:
            self.cv.delete("pick")
            return
        if w > 800 or h > 800:
            self.cv.delete("pick")
            messagebox.showinfo("辞書に登録", "範囲が広すぎます。1字か1語を囲んでください。", parent=self)
            return
        register_glyph(self, self.app.pj.dic, self.im.crop(box), self.source,
                       lambda: self.app.status.set("画像を辞書に登録しました"))

    def set_scale(self, s):
        self.scale = max(0.05, min(s, 6.0))
        w, h = int(self.im.size[0] * self.scale), int(self.im.size[1] * self.scale)
        im = self.im.resize((max(1, w), max(1, h)), Image.LANCZOS if self.scale < 1 else Image.BICUBIC)
        if self.box:
            d = ImageDraw.Draw(im)
            x0, y0, x1, y1 = [v * self.scale for v in self.box]
            d.rectangle((x0, y0, x1, y1), outline=(220, 30, 30), width=max(2, int(3 * min(self.scale, 2))))
        self.tk_im = ImageTk.PhotoImage(im)
        self.cv.delete("all")
        self.cv.create_image(0, 0, anchor="nw", image=self.tk_im)
        self.cv.configure(scrollregion=(0, 0, w, h))
        self.lab.configure(text=f"{int(self.scale * 100)}%  (ドラッグで移動 / ホイールで拡大縮小)")

    def zoom(self, k):
        self.set_scale(self.scale * k)

    def fit(self):
        W, H = max(1, self.cv.winfo_width()), max(1, self.cv.winfo_height())
        self.set_scale(min(W / self.im.size[0], H / self.im.size[1]))

    def goto_box(self):
        if not self.box:
            return
        x0, y0, x1, y1 = self.box
        s = min(1.5, max(0.3, (self.cv.winfo_width() * 0.8) / max(1, x1 - x0)))
        self.set_scale(s)
        W, H = self.im.size[0] * self.scale, self.im.size[1] * self.scale
        self.cv.xview_moveto(max(0, (x0 * self.scale - 80) / W))
        self.cv.yview_moveto(max(0, (y0 * self.scale - 80) / H))


# ====================================================================== 本体
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("転記表作成アプリ")
        w = min(1440, self.winfo_screenwidth() - 20)
        h = min(920, self.winfo_screenheight() - 80)
        self.geometry(f"{w}x{h}")
        self._fonts()
        self.settings = Settings.load()
        self.pj = Project(self.settings)
        self._working = False        # 読み取りなどの処理中
        self._startup_restore()
        self.cur_parcel = None
        self._imgs = [None, None]
        self._cur = None             # (image_path, box)
        self.report_callback_exception = self._cb_exc
        self._icon()
        self._menu()
        self._ui()
        self._fill_parcels()
        self._fill_spots()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind_all("<Control-s>", lambda e: self.file_save())
        self.bind_all("<Control-o>", lambda e: self.file_open())
        self._tick_title()
        for arg in sys.argv[1:2]:                     # .chiban / .tenkihyo をダブルクリックして起動した場合
            if arg.lower().endswith((".chiban", ".tenkihyo")) and os.path.isfile(arg):
                self.after(400, lambda f=arg: self._open_path(f))

    def _fonts(self):
        """標準より少し大きい文字にする(行の高さも合わせる)。"""
        for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont", "TkFixedFont"):
            tkfont.nametofont(name).configure(size=11)
        lh = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        ttk.Style().configure("Treeview", rowheight=lh + 8)
        self.option_add("*TCombobox*Listbox.font", "TkDefaultFont")

    # ---------------------------------------------------------------- 起動・終了・保存ファイル
    def _startup_restore(self):
        if self.pj.startup():
            if messagebox.askyesno("前回の作業を復元", "前回、アプリが正常に終了しなかったようです。\n"
                                   "そのときの作業を復元しますか?\n\n"
                                   "「いいえ」を選ぶと、その作業は破棄されます。"):
                try:
                    self.pj.restore_crashed()
                except Exception:
                    log_exc()
                    messagebox.showerror("復元できませんでした", f"復元に失敗したため、空の状態で始めます。\n詳細: {LOG}")
                    self.pj.discard_work()
            else:
                self.pj.discard_work()

    def _tick_title(self):
        name = self.pj.file.name if self.pj.file else "(未保存)"
        mark = " *" if self.pj.dirty and self.pj.has_work else ""
        t = f"転記表作成アプリ - {name}{mark}"
        if self.title() != t:
            self.title(t)
        self.after(800, self._tick_title)

    def _confirm_discard(self, what: str) -> bool:
        """未保存の変更があれば確認する。続行してよければ True。"""
        if self._working:
            messagebox.showinfo(what, "読み取りなどの処理中です。終わってから操作してください。")
            return False
        self._flush_address()
        if not (self.pj.dirty and self.pj.has_work):
            return True
        a = messagebox.askyesnocancel(what, "保存していない変更があります。保存しますか?\n\n"
                                      "「いいえ」を選ぶと、編集中のデータは消えます。")
        if a is None:
            return False
        if a:
            return self.file_save()
        return True

    def file_save(self) -> bool:
        if self.pj.file and Path(self.pj.file).suffix.lower() == ".chiban":
            return self._save_to(self.pj.file)
        return self.file_save_as()

    def file_save_as(self) -> bool:
        f = filedialog.asksaveasfilename(defaultextension=".chiban", initialfile="地番データ.chiban",
                                         filetypes=[("地番データ(.chiban)", "*.chiban")])
        return self._save_to(f) if f else False

    def _save_to(self, f) -> bool:
        self._flush_address()
        try:
            self.pj.save_file(f)
        except Exception as e:
            log_exc()
            messagebox.showerror("保存できませんでした", f"{e}\n\n詳細: {LOG}")
            return False
        self.status.set(f"保存しました: {f}")
        return True

    def file_open(self):
        if not self._confirm_discard("開く"):
            return
        f = filedialog.askopenfilename(filetypes=[("地番データ(.chiban)・旧作業ファイル(.tenkihyo)", "*.chiban *.tenkihyo"),
                                                  ("すべて", "*.*")])
        if not f:
            return
        self._open_path(f)

    def _open_path(self, f):
        try:
            self.pj.open_file(f)
        except Exception as e:
            log_exc()
            self.pj.discard_work()
            messagebox.showerror("開けませんでした", f"{e}\n\n詳細: {LOG}")
        self._after_replace()
        self.status.set(f"開きました: {f}")

    def file_new(self):
        if not self._confirm_discard("新規"):
            return
        self.pj.new_project()
        self._after_replace()
        self.status.set("新規の状態です")

    def _after_replace(self):
        self.cur_parcel = None
        self._addr_parcel = None                      # 入れ替え前の欄の内容は持ち込まない
        self._show_address()
        self._fill_parcels()
        self._fill_rows()
        self._fill_spots()

    def on_close(self):
        if not self._confirm_discard("終了"):
            return
        self.pj.close_session()
        self.destroy()

    def _icon(self):
        try:
            self._icon_img = ImageTk.PhotoImage(Image.open(APP / "assets" / "icon.png"))
            self.iconphoto(True, self._icon_img)
            if sys.platform == "win32":
                self.iconbitmap(str(APP / "assets" / "icon.ico"))
        except Exception:
            pass

    def _menu(self):
        bar = tk.Menu(self)
        fm = tk.Menu(bar, tearoff=0)
        fm.add_command(label="資料を追加して読み取る…", command=self.pick_files)
        fm.add_command(label="資料をフォルダごと追加して読み取る…", command=self.pick_dir)
        fm.add_command(label="AI相談セットを出力", command=self.make_sets)
        fm.add_command(label="AIの回答を取り込む…", command=self.import_answer)
        fm.add_command(label="転記表Excelを出力…", command=self.export)
        fm.add_separator()
        fm.add_command(label="新規", command=self.file_new)
        fm.add_command(label="開く…  (Ctrl+O)", command=self.file_open)
        fm.add_command(label="上書き保存  (Ctrl+S)", command=self.file_save)
        fm.add_command(label="名前を付けて保存…", command=self.file_save_as)
        fm.add_separator()
        fm.add_command(label="終了", command=self.on_close)
        bar.add_cascade(label="ファイル", menu=fm)
        sm = tk.Menu(bar, tearoff=0)
        sm.add_command(label="詳細設定…(OCRエンジンの場所など)", command=self.settings_dialog)
        self._paint = tk.BooleanVar(value=self.settings.paint_cells)
        sm.add_checkbutton(label="Excelで要確認のセルを色付けする", variable=self._paint, command=self._toggle_paint)
        bar.add_cascade(label="設定", menu=sm)
        m = tk.Menu(bar, tearoff=0)
        m.add_command(label="登録内容を見る…", command=lambda: DictionaryWindow(self, self.pj.dic))
        m.add_separator()
        m.add_command(label="辞書を書き出す…", command=self.dict_export)
        m.add_command(label="辞書を取り込む(足し合わせ)…", command=self.dict_import)
        m.add_separator()
        m.add_command(label="既存の転記表から辞書を作る…", command=self.learn_xlsx)
        m.add_command(label="辞書のフォルダを開く", command=lambda: open_folder(self.pj.dic.path.parent))
        bar.add_cascade(label="辞書", menu=m)
        h = tk.Menu(bar, tearoff=0)
        h.add_command(label="使い方", command=self.howto)
        h.add_separator()
        h.add_command(label="このアプリについて(ライセンス表記)", command=self.about)
        bar.add_cascade(label="ヘルプ", menu=h)
        self.config(menu=bar)

    def _toggle_paint(self):
        self.settings.paint_cells = bool(self._paint.get())
        self.settings.save()

    def dict_export(self):
        f = filedialog.asksaveasfilename(defaultextension=".zip", initialfile="辞書.zip",
                                         filetypes=[("辞書(.zip)", "*.zip")])
        if f:
            n, g = self.pj.dic.export_to(f)
            messagebox.showinfo("辞書を書き出す", f"文字 {n}件、画像 {g}件を書き出しました。\n{f}\n\n"
                                "※ 所有者名や登記簿の切り抜きが含まれます。渡す相手を確認してください。")

    def dict_import(self):
        f = filedialog.askopenfilename(filetypes=[("辞書(.zip・以前の.csv)", "*.zip *.csv"), ("すべて", "*.*")])
        if not f:
            return
        if not messagebox.askyesno("辞書を取り込む", "選んだ辞書を、今の辞書に足し合わせます(上書きはしません)。\nよろしいですか?"):
            return
        try:
            a, mg, sk, g = self.pj.dic.import_from(f)
        except Exception as e:
            log_exc()
            messagebox.showerror("辞書を取り込む", f"読み込めませんでした: {e}")
            return
        messagebox.showinfo("辞書を取り込む", f"新しい項目: {a}件\n回数を合算した項目: {mg}件\n"
                            f"新しい画像: {g}件\n読み飛ばした行: {sk}件")

    def howto(self):
        if getattr(self, "_howto", None) and self._howto.winfo_exists():
            self._howto.lift()
            return
        dlg = self._howto = tk.Toplevel(self)
        dlg.title("使い方")
        dlg.geometry(f"{min(1240, self.winfo_screenwidth() - 40)}x{min(780, self.winfo_screenheight() - 80)}")
        pw = ttk.PanedWindow(dlg, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=6, pady=6)
        lb = tk.Listbox(pw, exportselection=False, width=28, font=("", 13), activestyle="none")
        pw.add(lb, weight=0)
        for name, _ in TOPICS:
            lb.insert("end", name)
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        nav = ttk.Frame(right)                       # 下の「前へ」「次へ」
        nav.pack(side="bottom", fill="x", pady=(6, 0))
        t = scrolledtext.ScrolledText(right, wrap="word", font=("", 13), padx=10, pady=8, spacing1=2)
        t.pack(fill="both", expand=True)

        def go(i):
            lb.selection_clear(0, "end")
            lb.selection_set(i)
            lb.see(i)
            show()

        imgs = []

        def show(_=None):
            import re as _re
            s = lb.curselection()
            i = s[0] if s else 0
            t.configure(state="normal")
            t.delete("1.0", "end")
            imgs.clear()
            t.insert("1.0", TOPICS[i][0] + "\n\n")
            t.tag_add("h", "1.0", "1.end")
            t.tag_configure("h", font=("", 16, "bold"), foreground="#1F3A5F")
            t.tag_configure("sub", font=("", 14, "bold"), foreground="#1F3A5F", spacing1=14, spacing3=4)
            width = max(500, min(960, t.winfo_width() - 50))
            for part in _re.split(r"\{\{img:([^}]+)\}\}", TOPICS[i][1]):
                if part.endswith(".png") and _re.fullmatch(r"[\w\-]+\.png", part):
                    try:
                        im = Image.open(APP / "assets" / "help" / part).convert("RGB")
                        if im.size[0] > width:
                            im = im.resize((width, int(im.size[1] * width / im.size[0])), Image.LANCZOS)
                        ph = ImageTk.PhotoImage(im)
                        imgs.append(ph)
                        t.image_create("end", image=ph, padx=4, pady=6)
                        t.insert("end", "\n")
                    except Exception:
                        t.insert("end", "(図を表示できませんでした)\n")
                else:
                    for line in (part.strip("\n").split("\n") if part.strip() else []):
                        t.insert("end", line + "\n", "sub" if line.startswith("■") else ())
            t.configure(state="disabled")
            for w in nav.winfo_children():
                w.destroy()
            if i > 0:
                RoundButton(nav, f"◀ 前へ: {TOPICS[i - 1][0]}", lambda: go(i - 1)).pack(side="left")
            if i < len(TOPICS) - 1:
                RoundButton(nav, f"次へ: {TOPICS[i + 1][0]} ▶", lambda: go(i + 1)).pack(side="right")
        lb.bind("<<ListboxSelect>>", show)
        lb.selection_set(0)
        show()

    def about(self):
        txt = ""
        for name in ("NOTICE.txt", "LICENSE"):
            p = APP / name
            if p.exists():
                txt += p.read_text(encoding="utf-8", errors="replace") + "\n\n"
        dlg = tk.Toplevel(self)
        dlg.title("このアプリについて")
        t = scrolledtext.ScrolledText(dlg, width=90, height=24)
        t.pack(padx=6, pady=6)
        t.insert("1.0", "転記表作成アプリ\nOCRエンジンは国立国会図書館の NDLOCR-Lite / NDL古典籍OCR-Lite(CC BY 4.0)を使用しています。\n\n"
                 + (txt or "(ライセンス表記ファイルが見つかりません)"))
        t.configure(state="disabled")

    def _cb_exc(self, et, ev, tb):                  # after()内の例外も記録する
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("".join(traceback.format_exception(et, ev, tb)) + "\n")
        messagebox.showerror("エラー", f"{ev}\n\n詳細: {LOG}")

    # ---------------------------------------------------------------- UI
    def _ui(self):
        top = ttk.Frame(self)
        top.pack(fill="x", padx=6, pady=(6, 0))
        RoundButton(top, "使い方", self.howto).pack(side="right", padx=(8, 0))
        acts = ttk.Frame(top)
        acts.pack(side="left")
        idle = lambda: not self._working
        DropButton(acts, "読み取る", [("資料を追加して読み取る…", self.pick_files),
                                  ("フォルダごと追加して読み取る…", self.pick_dir)], idle).pack(side="left")
        DropButton(acts, "AI相談", [("AI相談セットを出力", self.make_sets),
                                  ("AIの回答を取り込む…", self.import_answer)], idle).pack(side="left", padx=6)
        RoundButton(acts, "転記表Excel出力", self.export).pack(side="left")
        self.busy = BusyBar(acts)                      # 読み込み中だけボタンの位置に重ねる
        self.status = tk.StringVar(value="資料(PDF・JPEG等)を選んでください。読み込むたびに追加されます。")
        sl = ttk.Label(top, textvariable=self.status, anchor="w", justify="left")
        sl.pack(side="left", fill="x", expand=True, padx=(14, 0))
        sl.bind("<Configure>", lambda e: sl.configure(wraplength=max(200, e.width - 8)))

        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=6, pady=6)
        left = ttk.Frame(pw)
        pw.add(left, weight=0)
        pcard = Card(left, [("parcel", "地番")])
        pcard.pack(fill="both", expand=True, padx=(0, 4))
        pbody = pcard.body("parcel")
        ttk.Button(pbody, text="地番を修正…", command=self.rename_parcel_dialog).pack(side="bottom", fill="x", pady=(6, 0))
        self.addr = tk.Text(pbody, height=5, width=18, wrap="char", font="TkTextFont", borderwidth=0,
                            highlightthickness=1, highlightbackground="#C4C8CD")
        self.addr.pack(side="bottom", fill="x")
        self.addr.bind("<KeyRelease>", lambda e: self._addr_edited())
        self.addr.bind("<FocusOut>", lambda e: self._flush_address())
        self._addr_parcel, self._addr_job, self._addr_shown = None, None, ""
        ttk.Label(pbody, text="所在(B1)", style="parcel.Card.TLabel").pack(side="bottom", anchor="w", pady=(8, 2))
        self.plist = tk.Listbox(pbody, exportselection=False, width=18, height=6, borderwidth=0,
                                highlightthickness=1, highlightbackground="#C4C8CD")
        self.plist.pack(fill="both", expand=True)
        self.plist.bind("<<ListboxSelect>>", lambda e: self._select_parcel())
        pcard.fit()

        mid = ttk.Frame(pw)
        pw.add(mid, weight=5)
        card = Card(mid, [("rows", "転記表の行"), ("unread", "未読領域(機械が読めなかった所)")])
        card.pack(fill="both", expand=True)
        # ページ一覧: 見出し札の行の右端に置く
        ttk.Button(mid, text="ページ一覧(地番・種類の修正)", command=self.pages_dialog).place(
            relx=1.0, x=-2, y=0, anchor="ne")
        # --- 転記表の行
        t1 = card.body("rows")
        cols = ["確度", "順位番号"] + COLS + ["元ファイル(頁)", "要確認の理由"]
        st = ttk.Style()
        lh = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        st.configure("Tall.Treeview", rowheight=lh * 3 + 6)
        bt = ttk.Frame(t1, style="rows.Card.TFrame")
        bt.pack(side="top", fill="x", pady=(0, 6))
        ttk.Button(bt, text="修正する(ダブルクリック)", command=self.edit_row).pack(side="left")
        ttk.Button(bt, text="行を追加", command=lambda: self.add_row_dialog()).pack(side="left", padx=6)
        ttk.Button(bt, text="選んだ行を削除(Delete)", command=self.delete_rows).pack(side="left", padx=6)
        ttk.Button(bt, text="削除した行を見る/戻す", command=self.deleted_dialog).pack(side="left", padx=6)
        self.reason_full = tk.StringVar(value="")
        rl = ttk.Label(t1, textvariable=self.reason_full, justify="left", foreground="#7A3E00",
                       style="rows.Card.TLabel")
        rl.pack(side="bottom", fill="x", padx=4, pady=(2, 0))
        rl.bind("<Configure>", lambda e: rl.configure(wraplength=max(300, e.width - 8)))
        tf = ttk.Frame(t1)
        tf.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tf, columns=cols, show="headings", height=4, style="Tall.Treeview")
        for c, w in zip(cols, (44, 76, 92, 64, 90, 72, 72, 150, 90, 164, 232)):
            self.tree.heading(c, text=c)
            last = c == "要確認の理由"
            self.tree.column(c, width=w, anchor="w", stretch=last, minwidth=w)
        sy = ttk.Scrollbar(tf, orient="vertical", command=self.tree.yview)
        sx = ttk.Scrollbar(tf, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        sy.pack(side="right", fill="y")
        sx.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self._wrap_w = 0
        self.tree.bind("<Configure>", lambda e: self.after(150, self._rewrap))
        for k, bg in CONF_BG.items():
            self.tree.tag_configure(k, background=bg)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._show_source())
        self.tree.bind("<Double-1>", lambda e: self.edit_row())
        self.tree.bind("<Delete>", lambda e: self.delete_rows())
        # --- 未読領域
        t2 = card.body("unread")
        ttk.Label(t2, text="ここに出る範囲は転記表の行になっていません。画像を見て、行を追加してください。",
                  style="unread.Card.TLabel").pack(anchor="w")
        bt2 = ttk.Frame(t2, style="unread.Card.TFrame")
        bt2.pack(fill="x", pady=6)
        ttk.Button(bt2, text="ここから行を追加", command=self.add_from_spot).pack(side="left")
        ttk.Button(bt2, text="この箇所は不要(一覧から外す)", command=self.drop_spot).pack(side="left", padx=6)
        ttk.Button(bt2, text="文字を囲んで辞書に登録", command=self.pick_glyph).pack(side="left")
        scols = ("ページ", "元ファイル(頁)", "地番", "理由")
        self.stree = ttk.Treeview(t2, columns=scols, show="headings", height=6)
        for c, w in zip(scols, (72, 300, 120, 460)):
            self.stree.heading(c, text=c)
            self.stree.column(c, width=w)
        self.stree.pack(fill="both", expand=True)
        self.stree.bind("<<TreeviewSelect>>", lambda e: self._show_spot())
        self.stree.bind("<Double-1>", lambda e: self.add_from_spot())
        card.fit()
        # --- 画像(該当箇所のアップ + 用紙全体)
        img = ttk.Frame(mid)
        img.pack(fill="both", expand=True, pady=4)
        l1 = ttk.LabelFrame(img, text="該当箇所(アップ) ※クリックで拡大")
        l1.pack(side="left", fill="both", expand=True, padx=2)
        l2 = ttk.LabelFrame(img, text="用紙全体(赤枠=該当箇所) ※クリックで拡大")
        l2.pack(side="left", fill="both", expand=True, padx=2)
        self.src1 = ttk.Label(l1, relief="sunken", anchor="center")
        self.src1.pack(fill="both", expand=True)
        self.src2 = ttk.Label(l2, relief="sunken", anchor="center")
        self.src2.pack(fill="both", expand=True)
        for w in (self.src1, self.src2):
            w.bind("<Button-1>", lambda e: self.open_viewer())

    # ---------------------------------------------------------------- 実行
    def _progress(self, ph, i, n, msg):
        self.after(0, lambda: self.busy.update_progress(i, n, f"{ph}: {msg}"))

    def _blocked(self) -> bool:
        """読み込み中は、読み取り・AI相談・出力を受け付けない。"""
        if self._working:
            messagebox.showinfo("処理中", "読み取りの処理中です。終わってから操作してください。")
        return self._working

    def _run_bg(self, fn, done):
        self._working = True
        if DropButton._open_one:
            DropButton._open_one.close()
        self.busy.show("読み取り中…")

        def finish(r, err):
            self._working = False
            self.busy.hide()
            done(r, err)

        def w():
            try:
                r = fn()
                self.after(0, lambda r=r: finish(r, None))
            except Exception as e:
                log_exc()
                self.after(0, lambda err=e: finish(None, err))
        threading.Thread(target=w, daemon=True).start()

    def pick_files(self):
        if self._blocked():
            return
        fs = filedialog.askopenfilenames(initialdir=self.settings.last_input_dir or None,
                                         filetypes=[("資料", "*.pdf *.jpg *.jpeg *.png *.tif *.tiff"), ("すべて", "*.*")])
        if fs:
            self._start(list(fs))

    def pick_dir(self):
        if self._blocked():
            return
        d = filedialog.askdirectory(initialdir=self.settings.last_input_dir or None)
        if d:
            self._start([d])

    def _start(self, paths):
        self.settings.last_input_dir = str(Path(paths[0]).parent)
        self.settings.save()
        self.status.set("読み取りを開始します(数分かかります)")

        def done(n, err):
            if err:
                messagebox.showerror("読み取りに失敗しました", f"{err}\n\n詳細: {LOG}")
                self.status.set("失敗")
                return
            self.status.set(f"完了: 新しく{n}ページ追加。全{len(self.pj.pages)}ページ、{len(self.pj.parcels)}地番、"
                            f"未読領域 {sum(1 for s in self.pj.spots if not s.rid)}箇所")
            self._fill_parcels()
            self._fill_spots()
        self._run_bg(lambda: self.pj.add_files(paths, self._progress), done)

    def reset(self):
        self.file_new()

    # ---------------------------------------------------------------- 一覧
    def _addr_edited(self):
        if self._addr_job:
            self.after_cancel(self._addr_job)
        self._addr_job = self.after(600, self._flush_address)

    def _flush_address(self):
        """欄を人が書き換えていたら、表示している地番の所在として記録する。"""
        if self._addr_job:
            self.after_cancel(self._addr_job)
            self._addr_job = None
        num = self._addr_parcel
        if not num or num not in self.pj.parcels:
            return
        text = self.addr.get("1.0", "end").replace("\n", "").strip()
        if text == self._addr_shown:                     # 触っていなければ記録しない
            return
        typing = str(self.tk.call("focus")) == str(self.addr)
        if not text and typing:                          # 打ち直しの途中で自動の値に戻さない
            return
        self.pj.set_address(num, text)
        self._addr_shown = text
        if not text:
            self._show_address()

    def _show_address(self):
        """選んでいる地番の所在を欄に出す。地番がなければ入力できない。"""
        num = self.cur_parcel if self.cur_parcel in self.pj.parcels else None
        text = self.pj.address_of(num) if num else ""
        self.addr.configure(state="normal")
        if num != self._addr_parcel or text != self._addr_shown:
            self.addr.delete("1.0", "end")
            self.addr.insert("1.0", text)
        self._addr_parcel, self._addr_shown = num, text
        self.addr.configure(state="normal" if num else "disabled")

    def rename_parcel_dialog(self):
        if not self.cur_parcel:
            messagebox.showinfo("地番を修正", "左の一覧で、修正する地番を選んでください。")
            return
        self._flush_address()
        old = self.cur_parcel
        dlg = tk.Toplevel(self)
        dlg.title("地番を修正")
        ttk.Label(dlg, text=f"「{old}」の地番を、次のように直します。").grid(row=0, column=0, columnspan=2, padx=8, pady=6)
        ttk.Label(dlg, text="正しい地番").grid(row=1, column=0, sticky="e", padx=4)
        cb = ttk.Combobox(dlg, values=[k for k in self.pj.parcels if k != old], width=24)
        cb.grid(row=1, column=1, padx=4, sticky="w")
        if old != "(地番不明)":
            cb.set(old)
        ttk.Label(dlg, text="※ すでにある地番を入れると、その地番に統合します。\n※ 例: 123-4(半角ハイフン)。同じ地番のページも一緒に直ります。",
                  justify="left").grid(row=2, column=0, columnspan=2, padx=8, pady=6, sticky="w")

        def go():
            new = cb.get().strip()
            if not new:
                messagebox.showwarning("地番を修正", "正しい地番を入れてください。")
                return
            if new in self.pj.parcels and new != old:
                if not messagebox.askyesno("地番を修正", f"「{new}」はすでにあります。「{old}」の内容を統合しますか?"):
                    return
            dlg.destroy()
            self.status.set("地番を直して、読み取り結果を作り直しています…")
            self.update_idletasks()
            self.pj.rename_parcel(old, new)
            self._addr_parcel = None
            self.cur_parcel = new
            self._fill_parcels()
            self._fill_rows()
            self._fill_spots()
            self.status.set(f"地番を「{new}」に直しました")
        ttk.Button(dlg, text="直す", command=go).grid(row=3, column=1, sticky="e", padx=8, pady=8)

    def _fill_parcels(self):
        self._flush_address()
        if self.cur_parcel not in self.pj.parcels:
            self.cur_parcel = next(iter(self.pj.parcels), None)
        keep = self.cur_parcel
        self.plist.delete(0, "end")
        for k, pc in self.pj.parcels.items():
            low = sum(1 for r in pc.rows if r.conf != "高" and not r.meta.get("skip"))
            self.plist.insert("end", f"{k}" + (f"  ⚠{low}" if low else ""))
        self._keys = list(self.pj.parcels)
        if keep in self._keys:
            self.plist.selection_set(self._keys.index(keep))
            self._fill_rows()
        self._show_address()

    def _select_parcel(self):
        s = self.plist.curselection()
        if s:
            self._flush_address()
            self.cur_parcel = self._keys[s[0]]
            self._show_address()
            self._fill_rows()

    def _wrap(self, text: str, width_px: int, lines: int = 3) -> str:
        """列の幅で折り返す(最大 lines 行。超えたら「…」)。"""
        f = tkfont.nametofont("TkDefaultFont")
        per = max(6, (width_px - 14) // max(1, f.measure("あ")))
        out = []
        for part in (text or "").split("\n"):
            while part:
                out.append(part[:per])
                part = part[per:]
        if len(out) > lines:
            out = out[:lines]
            out[-1] = out[-1][:-1] + "…"
        return "\n".join(out)

    def _rewrap(self):
        w = int(self.tree.column("要確認の理由", "width"))
        if abs(w - self._wrap_w) > 24:
            sel = self.tree.selection()
            self._fill_rows()
            if sel and self.tree.exists(sel[0]):
                self.tree.selection_set(sel[0])

    def _fill_rows(self):
        self.tree.delete(*self.tree.get_children())
        self.reason_full.set("")
        if not self.cur_parcel or self.cur_parcel not in self.pj.parcels:
            return
        w = int(self.tree.column("要確認の理由", "width"))
        self._wrap_w = w
        for r in self.pj.parcels[self.cur_parcel].rows:
            if r.meta.get("skip"):
                continue
            vals = [r.conf, r.meta.get("order", ""), r.date] + [getattr(r, k) for k in COL_KEYS[1:]] + [
                self.pj.src_of(r), self._wrap("；".join(r.flags), w)]
            self.tree.insert("", "end", iid=str(r.rid), values=vals, tags=(r.conf,))

    def _fill_spots(self):
        self.stree.delete(*self.stree.get_children())
        pg = {p.pid: p for p in self.pj.pages}
        for i, sp in enumerate(self.pj.spots):
            if sp.rid:            # 行になっているもの(確度が低い行)は左の表で確認する
                continue
            p = pg.get(sp.pid)
            self.stree.insert("", "end", iid=str(i), values=(
                sp.pid, f"{Path(p.file).name} {p.index}頁" if p else "", sp.parcel, sp.reason))

    def _row(self):
        s = self.tree.selection()
        if not s or not self.cur_parcel:
            return None
        return next((r for r in self.pj.parcels[self.cur_parcel].rows if str(r.rid) == s[0]), None)

    def _spot(self):
        s = self.stree.selection()
        return self.pj.spots[int(s[0])] if s else None

    # ---------------------------------------------------------------- 画像
    def _page(self, pid):
        return next((p for p in self.pj.pages if p.pid == pid), None)

    def _show(self, pid, box):
        pg = self._page(pid)
        if not pg:
            return
        self._cur = (pg.image, tuple(box) if box else None, f"{Path(pg.file).name} {pg.index}頁")
        im = Image.open(pg.image).convert("RGB")
        if box:
            x0, y0, x1, y1 = box
            c = im.crop((max(0, x0 - 60), max(0, y0 - 40), min(im.size[0], x1 + 60), min(im.size[1], y1 + 40)))
        else:
            c = im.copy()
        c.thumbnail((560, 300))
        full = im.copy()
        if box:
            ImageDraw.Draw(full).rectangle(box, outline=(220, 30, 30), width=max(4, im.size[0] // 200))
        full.thumbnail((380, 300))
        self._imgs = [ImageTk.PhotoImage(c), ImageTk.PhotoImage(full)]
        self.src1.configure(image=self._imgs[0])
        self.src2.configure(image=self._imgs[1])

    def _show_source(self):
        r0 = self._row()
        self.reason_full.set(("要確認の理由: " + "；".join(r0.flags)) if r0 and r0.flags else "")
        r = self._row()
        if r and r.page:
            self._show(r.page, r.box)

    def _show_spot(self):
        sp = self._spot()
        if sp:
            self._show(sp.pid, sp.box)

    def open_viewer(self):
        if self._cur:
            Viewer(self, self._cur[0], self._cur[1], self._cur[2])

    # ---------------------------------------------------------------- 修正・追加
    def delete_rows(self):
        sel = self.tree.selection()
        if not sel or not self.cur_parcel:
            return
        n = len(sel)
        if not messagebox.askyesno("行を削除", f"選んだ{n}行を削除します。\n(再読み取りしても復活しません。「削除した行を見る/戻す」で戻せます)"):
            return
        self.pj.delete_rows(self.cur_parcel, [int(i) for i in sel])
        self._fill_rows()
        self._fill_parcels()

    def deleted_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("削除した行")
        cols = ("地番", "変更年月日") + tuple(COLS[1:]) + ("元ファイル(頁)",)
        tv = ttk.Treeview(dlg, columns=cols, show="headings", height=14)
        for c in cols:
            tv.heading(c, text=c)
            tv.column(c, width=130 if c != "元ファイル(頁)" else 260)
        tv.pack(fill="both", expand=True, padx=6, pady=6)

        def fill():
            tv.delete(*tv.get_children())
            for i, d in enumerate(self.pj.deleted):
                r = d["row"]
                tv.insert("", "end", iid=str(i), values=(d["parcel"], r.date) +
                          tuple(getattr(r, k) for k in COL_KEYS[1:]) + (self.pj.src_of(r),))
        fill()

        def restore():
            s = sorted((int(i) for i in tv.selection()), reverse=True)
            for i in s:
                self.pj.restore_row(i)
            fill()
            self._fill_rows()
            self._fill_parcels()
        ttk.Button(dlg, text="選んだ行を元に戻す", command=restore).pack(pady=6)

    def _crop_thumb(self, parent, pid, box):
        pg = self._page(pid)
        if not pg:
            return None
        im = Image.open(pg.image).convert("RGB")
        if box:
            x0, y0, x1, y1 = box
            im = im.crop((max(0, x0 - 60), max(0, y0 - 40), min(im.size[0], x1 + 60), min(im.size[1], y1 + 40)))
        im.thumbnail((620, 220))
        ph = ImageTk.PhotoImage(im)
        lab = ttk.Label(parent, image=ph, relief="sunken")
        lab.image = ph
        lab.bind("<Button-1>", lambda e: Viewer(self, pg.image, tuple(box) if box else None,
                                                f"{Path(pg.file).name} {pg.index}頁"))
        return lab

    def _candidates(self, parent, pid, box, ents):
        """切り出し範囲に、辞書の画像と似た部分があれば候補のボタンを出す。押すと、選んでいる欄に入る。"""
        pg = self._page(pid)
        glyphs = self.pj.dic.glyph_list()
        if not pg or not glyphs:
            return
        focused = []
        for e in ents.values():
            e.bind("<FocusIn>", lambda ev, w=e: focused.__setitem__(slice(None), [w]), add="+")
        fr = ttk.Frame(parent)
        fr.pack(anchor="w", pady=(4, 0))
        msg = ttk.Label(fr, text="辞書の画像を探しています…")
        msg.pack(side="left")

        def run():
            if not fr.winfo_exists():
                return
            im = Image.open(pg.image).convert("RGB")
            x0, y0, x1, y1 = box
            region = im.crop((max(0, int(x0) - 10), max(0, int(y0) - 10),
                              min(im.size[0], int(x1) + 10), min(im.size[1], int(y1) + 10)))
            found = find_similar(region, glyphs)
            if not found:
                msg.configure(text="辞書に似た画像は見つかりません")
                return
            msg.configure(text="似た画像の候補(欄を選んでから押す。必ず原本と見比べる):")

            def insert(text):
                if focused:
                    focused[0].insert("insert", text)
                else:
                    messagebox.showinfo("候補", "先に、入れたい欄をクリックしてください。", parent=fr.winfo_toplevel())
            for g in found:
                t = Image.open(g["path"]).convert("RGB")
                t.thumbnail((60, 36))
                ph = ImageTk.PhotoImage(t)
                b = ttk.Button(fr, image=ph, text=f" {g['right']}", compound="left", takefocus=0,
                               command=lambda v=g["right"]: insert(v))
                b.image = ph
                b.pack(side="left", padx=3)
        self.after(80, run)

    def pick_glyph(self):
        """選んでいる箇所(なければ行の出典)の用紙を開き、囲んで登録する。"""
        sp = self._spot()
        if sp:
            pid, box = sp.pid, sp.box
        else:
            r = self._row()
            pid, box = (r.page, r.box) if r and r.page else (None, None)
        pg = self._page(pid) if pid else None
        if not pg:
            messagebox.showinfo("辞書に登録", "登録したい箇所を、一覧から選んでください。")
            return
        v = Viewer(self, pg.image, tuple(box) if box else None, f"{Path(pg.file).name} {pg.index}頁", pick=True)
        if box:
            v.after(300, v.goto_box)

    def edit_row(self):
        r = self._row()
        if not r:
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"{self.cur_parcel} の行を修正")
        ttk.Label(dlg, text=f"元: {self.pj.src_of(r) or '(なし)'}  ※画像クリックで用紙全体を拡大").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=6, pady=2)
        head = ttk.Frame(dlg)
        head.grid(row=1, column=0, columnspan=2, padx=6, pady=3)
        th = self._crop_thumb(head, r.page, r.box) if r.page else None
        if th:
            th.pack()
        ents = {}
        ttk.Label(dlg, text="順位番号(出力には出ません)").grid(row=2, column=0, sticky="e", padx=4, pady=2)
        eo = ttk.Entry(dlg, width=12)
        eo.insert(0, r.meta.get("order", ""))
        eo.grid(row=2, column=1, sticky="w", padx=4)
        for i, (c, k) in enumerate(zip(COLS, COL_KEYS)):
            ttk.Label(dlg, text=c).grid(row=i + 3, column=0, sticky="e", padx=4, pady=2)
            e = ttk.Entry(dlg, width=56)
            e.insert(0, getattr(r, k))
            e.grid(row=i + 3, column=1, padx=4)
            ents[k] = e
        if r.page and r.box:
            self._candidates(head, r.page, r.box, ents)
        n = len(COLS) + 3
        if r.flags:
            ttk.Label(dlg, text="要確認の理由: " + "；".join(r.flags), wraplength=520, justify="left",
                      foreground="#7A3E00").grid(row=n, column=0, columnspan=2, sticky="w", padx=6, pady=2)
            n += 1
        ttk.Label(dlg, text="確度を選んで「保存」します(選ばなければ今のまま)。直した読みは、確度に関係なく\n"
                            "元ファイル・頁つきで辞書に覚えられます。分筆欄は「1，2，3へ」「1から」の形で入力します。",
                  justify="left").grid(row=n, column=0, columnspan=2, padx=6, pady=4, sticky="w")
        bf = ttk.Frame(dlg)
        bf.grid(row=n + 1, column=0, columnspan=2, sticky="e", pady=6, padx=6)
        conf = tk.StringVar(value=r.conf)
        ttk.Label(bf, text="確度:").pack(side="left", padx=(0, 4))
        for v, bg in (("低", CONF_BG["低"]), ("中", CONF_BG["中"]), ("高", CONF_BG["高"])):
            tk.Radiobutton(bf, text=v, value=v, variable=conf, indicatoron=False, width=4, pady=2,
                           bg=bg, selectcolor="#6FA8DC", activebackground=bg).pack(side="left", padx=2)

        def save():
            self.pj.edit(self.cur_parcel, r.rid, conf=conf.get(), order=eo.get(),
                         **{k: e.get().strip() for k, e in ents.items()})
            dlg.destroy()
            self._fill_rows()
            self._fill_parcels()
        ttk.Button(bf, text="保存", command=save).pack(side="left", padx=(14, 0))

    def add_row_dialog(self, parcel=None, pid="", box=None):
        dlg = tk.Toplevel(self)
        dlg.title("行を追加")
        pages = [f"{p.pid}  {Path(p.file).name} {p.index}頁" for p in self.pj.pages]
        ttk.Label(dlg, text="地番").grid(row=0, column=0, sticky="e", padx=4, pady=3)
        cp = ttk.Combobox(dlg, values=list(self.pj.parcels), width=30)
        cp.set(parcel if parcel is not None else (self.cur_parcel or ""))
        cp.grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(dlg, text="元のページ").grid(row=1, column=0, sticky="e", padx=4, pady=3)
        pc = ttk.Combobox(dlg, values=pages, width=60, state="readonly")
        pc.grid(row=1, column=1, sticky="w", padx=4)
        if pid:
            for v in pages:
                if v.startswith(pid + " "):
                    pc.set(v)
        thbox = ttk.Frame(dlg)
        thbox.grid(row=2, column=0, columnspan=2)
        if pid:
            t = self._crop_thumb(thbox, pid, box)
            if t:
                t.pack()
        ents = {}
        ttk.Label(dlg, text="順位番号(出力には出ません・空欄可)").grid(row=3, column=0, sticky="e", padx=4, pady=2)
        eo = ttk.Entry(dlg, width=12)
        eo.grid(row=3, column=1, sticky="w", padx=4)
        for i, (c, k) in enumerate(zip(COLS, COL_KEYS)):
            ttk.Label(dlg, text=c).grid(row=i + 4, column=0, sticky="e", padx=4, pady=2)
            e = ttk.Entry(dlg, width=56)
            e.grid(row=i + 4, column=1, padx=4)
            ents[k] = e
        if pid and box:
            self._candidates(thbox, pid, box, ents)
        n = len(COLS) + 4
        ttk.Label(dlg, text="日付は S45.9.11 / S45. / M30 の形。分岐は「1，2，3へ」「1から」。").grid(
            row=n, column=0, columnspan=2)

        def save():
            if not cp.get().strip():
                messagebox.showwarning("行を追加", "地番を入れてください。")
                return
            if not any(e.get().strip() for k, e in ents.items() if k != "date"):
                messagebox.showwarning("行を追加", "日付以外の欄を1つは入れてください。")
                return
            sel = pc.get().split()[0] if pc.get() else pid
            self.pj.add_row(cp.get().strip(), {k: e.get() for k, e in ents.items()}, sel,
                            box if sel == pid else None, order=eo.get())
            dlg.destroy()
            self.cur_parcel = cp.get().strip()
            self._fill_parcels()
            self._fill_spots()
        ttk.Button(dlg, text="追加", command=save).grid(row=n + 1, column=1, sticky="e", pady=6, padx=6)

    def add_from_spot(self):
        sp = self._spot()
        if sp:
            self.add_row_dialog(sp.parcel if sp.parcel in self.pj.parcels else "", sp.pid, sp.box)

    def drop_spot(self):
        sp = self._spot()
        if sp:
            self.pj.resolve_spot(sp.pid, sp.box)
            self.pj.save()
            self._fill_spots()

    # ---------------------------------------------------------------- AI相談セット
    EXPLAIN_SET = (
        "【AIに渡すもの(各セットごとに2つ)】\n"
        "  1. セットのフォルダにある画像(images.png)を添付する\n"
        "  2. 同じフォルダの prompt.txt を開き、中の文章を全部コピーしてAIのチャットに貼る\n"
        "  ※ フォルダごと渡す必要はありません(set.json と answer.txt はこのアプリ用)\n\n"
        "【アプリに取り込むもの】\n"
        "  ・AIが返した回答の文章(【1】【2】…の形)だけ\n"
        "  ・取り込むとき、そのセットのフォルダ(set.json がある所)を選ぶ\n"
        "  ・回答は「AIの回答を取り込む」の貼り付け欄に貼る(answer.txt に貼って保存しておき、\n"
        "    「テキストファイルから」で読み込んでもよい)\n"
        "  ・取り込んだ回答は確度「中」まで。画像と見比べて、「高」を選んで保存すると確定する")

    def make_sets(self):
        if self._blocked():
            return
        if not self.pj.spots:
            messagebox.showinfo("AI相談セット", "AIに相談する箇所はありません。")
            return
        pages = {p.pid: p for p in self.pj.pages}
        shown = self.pj.spots                      # 確認中に内容が変わったら、書き出さない
        win = AiPreview(self, self.pj.plan_ai_sets(), pages, self.settings.prompt_name,
                        lambda groups, w: self._write_sets(groups, w, shown),
                        lambda pg, box: Viewer(self, pg.image, tuple(box) if box else None,
                                               f"{Path(pg.file).name} {pg.index}頁"))

    def _write_sets(self, groups, preview, shown):
        if self._working or self.pj.spots is not shown:
            messagebox.showinfo("AI相談セット", "確認している間に内容が変わりました。もう一度「AI相談セットを出力」から開いてください。",
                                parent=preview)
            preview.destroy()
            return
        out = filedialog.askdirectory(title="セットの保存先", initialdir=self.settings.last_output_dir or None,
                                      parent=preview)
        if not out:
            return
        self.settings.last_output_dir = out
        self.settings.save()
        sets = self.pj.make_ai_sets(Path(out), groups)
        preview.destroy()
        dlg = tk.Toplevel(self)
        dlg.title(f"AI相談セット {len(sets)}個を作りました")
        ttk.Label(dlg, text=self.EXPLAIN_SET, justify="left").pack(padx=10, pady=8, anchor="w")
        lb = tk.Listbox(dlg, height=min(12, len(sets)), width=80, exportselection=False)
        for s in sets:
            lb.insert("end", f"{Path(s['dir']).name}   {len(s['spots'])}箇所   画像{len(s['images'])}枚")
        lb.pack(padx=10, fill="x")
        lb.selection_set(0)
        bt = ttk.Frame(dlg)
        bt.pack(pady=8)

        def cur():
            s = lb.curselection()
            return sets[s[0] if s else 0]

        def copy_prompt():
            self.clipboard_clear()
            self.clipboard_append(cur()["prompt"])
            self.status.set("prompt の文章をコピーしました。AIのチャットに貼ってください。")
        ttk.Button(bt, text="選んだセットのフォルダを開く", command=lambda: open_folder(cur()["dir"])).pack(side="left", padx=4)
        ttk.Button(bt, text="prompt の文章をコピー", command=copy_prompt).pack(side="left", padx=4)
        ttk.Button(bt, text="閉じる", command=dlg.destroy).pack(side="left", padx=4)

    def import_answer(self):
        if self._blocked():
            return
        d = filedialog.askdirectory(title="取り込むセットのフォルダ(set.json がある所)",
                                    initialdir=self.settings.last_output_dir or None)
        if not d:
            return
        if not (Path(d) / "set.json").exists():
            messagebox.showwarning("取り込み", "このフォルダに set.json がありません。AI相談セットのフォルダを選んでください。")
            return
        dlg = tk.Toplevel(self)
        dlg.title(f"AIの回答を貼り付け: {Path(d).name}")
        ttk.Label(dlg, text="AIが返した回答の文章(【1】【2】…の形)を貼ってください。画像やプロンプトは不要です。\n"
                            "answer.txt に貼って保存した場合は「テキストファイルから」で読み込めます。",
                  justify="left").pack(padx=8, pady=4, anchor="w")
        t = scrolledtext.ScrolledText(dlg, width=90, height=26)
        t.pack(padx=6, pady=6)
        bt = ttk.Frame(dlg)
        bt.pack(fill="x", pady=4)

        def from_file():
            f = filedialog.askopenfilename(initialdir=d, filetypes=[("テキスト", "*.txt"), ("すべて", "*.*")])
            if f:
                t.delete("1.0", "end")
                t.insert("1.0", Path(f).read_text(encoding="utf-8", errors="replace"))

        def go():
            log = self.pj.import_answer(Path(d), t.get("1.0", "end"))
            dlg.destroy()
            self._fill_parcels()
            self._fill_spots()
            messagebox.showinfo("取り込み結果", "\n".join(log) or "反映された回答はありません。")
        ttk.Button(bt, text="テキストファイルから", command=from_file).pack(side="left", padx=6)
        ttk.Button(bt, text="取り込む", command=go).pack(side="right", padx=6)

    # ---------------------------------------------------------------- 出力ほか
    def pages_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("ページ一覧")
        cols = ("ページ", "元ファイル", "頁", "種類", "地番", "除外")
        tv = ttk.Treeview(dlg, columns=cols, show="headings", height=20)
        for c, w in zip(cols, (72, 340, 52, 110, 140, 72)):
            tv.heading(c, text=c)
            tv.column(c, width=w)
        tv.pack(fill="both", expand=True, padx=6, pady=6)

        def fill():
            tv.delete(*tv.get_children())
            for p in self.pj.pages:
                tv.insert("", "end", iid=p.pid, values=(p.pid, Path(p.file).name, p.index, p.doc_type,
                          p.parcel + ("(推測)" if p.parcel_guess else ""), "除外" if p.excluded else ""))
        fill()

        def view(_=None):
            s = tv.selection()
            pg = self._page(s[0]) if s else None
            if pg:
                Viewer(self, pg.image, None, f"{Path(pg.file).name} {pg.index}頁")
        tv.bind("<Double-1>", view)
        f = ttk.Frame(dlg)
        f.pack(fill="x", padx=6, pady=4)
        ttk.Label(f, text="地番").pack(side="left")
        e = ttk.Entry(f, width=14)
        e.pack(side="left", padx=4)
        cb = ttk.Combobox(f, values=DOC_TYPES, width=10, state="readonly")
        cb.pack(side="left", padx=4)
        ex = tk.BooleanVar()
        ttk.Checkbutton(f, text="除外", variable=ex).pack(side="left")

        def apply():
            s = tv.selection()
            for pid in s:
                self.pj.set_page(pid, parcel=e.get() or None, doc_type=cb.get() or None,
                                 excluded=True if ex.get() else None)
            fill()
            self._fill_parcels()
            self._fill_spots()
        ttk.Button(f, text="選んだページに反映して再解析", command=apply).pack(side="left", padx=8)
        ttk.Label(f, text="(ダブルクリックでページを拡大表示)").pack(side="left")

    def export(self):
        self._flush_address()
        if self._blocked():
            return
        if not self.pj.parcels:
            messagebox.showinfo("出力", "先に資料を読み取ってください。")
            return
        f = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile="転記表.xlsx",
                                         initialdir=self.settings.last_output_dir or None,
                                         filetypes=[("Excel", "*.xlsx")])
        if not f:
            return
        base = None
        if messagebox.askyesno("出力", "既存の転記表に追記しますか?\n(はい: 既存の転記表を選ぶ / いいえ: 新規に作る)"):
            base = filedialog.askopenfilename(filetypes=[("Excel", "*.xlsx")])
        self.pj.export(f, base or None)
        messagebox.showinfo("出力", f"出力しました:\n{f}\n要確認の項目は「確認メモ」シートにあります(元ファイル・頁つき)。")

    def learn_xlsx(self):
        f = filedialog.askopenfilename(filetypes=[("Excel", "*.xlsx")])
        if f:
            n = self.pj.dic.learn_workbook(f)
            messagebox.showinfo("辞書", f"{n}件を辞書に追加しました。")

    def settings_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("設定")
        fields = [("OCRエンジンの場所", "engines_dir"),
                  ("OCR用Pythonのパス(空欄なら自動)", "engine_python"), ("AI相談セット1回の最大件数", "batch_size")]
        ents = {}
        for i, (lab, k) in enumerate(fields):
            ttk.Label(dlg, text=lab).grid(row=i, column=0, sticky="e", padx=4, pady=3)
            e = ttk.Entry(dlg, width=60)
            e.insert(0, str(getattr(self.settings, k)))
            e.grid(row=i, column=1, padx=4)
            ents[k] = e
        ttk.Label(dlg, text="※所在は、画面左の「所在」欄で入力します。色付けはメニュー「設定」にあります。").grid(
            row=len(fields), column=1, sticky="w")

        def save():
            for k, e in ents.items():
                v = e.get().strip()
                setattr(self.settings, k, int(v) if k == "batch_size" and v.isdigit() else v)
            self.settings.save()
            dlg.destroy()
        ttk.Button(dlg, text="保存", command=save).grid(row=len(fields) + 1, column=1, sticky="e", pady=6)


if __name__ == "__main__":
    try:
        App().mainloop()
    except Exception:
        log_exc()
        raise
