# -*- coding: utf-8 -*-
"""別窓: AI相談セットの出力前の確認、辞書の一覧、画像→文字の登録。"""
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter import font as tkfont

from PIL import Image, ImageTk

from . import aiset
from .wareki import OLD_NUMERALS
from .widgets import RoundButton

KIND_LABEL = {"name": "名前", "chimoku": "地目", "term": "用語", "date": "変更年月日", "merge": "合筆",
              "split": "分筆", "kanchi": "換地処分"}


def _fit_window(win, w, h):
    win.geometry(f"{min(w, win.winfo_screenwidth() - 40)}x{min(h, win.winfo_screenheight() - 80)}")


class Scroll(ttk.Frame):
    """縦に送れる枠。中身は self.inner に置く。"""

    def __init__(self, master):
        super().__init__(master)
        self.cv = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        sy = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.cv.configure(yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        self.cv.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.cv)
        self.cv.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self.bind_wheel(self.cv)

    def bind_wheel(self, w):
        w.bind("<MouseWheel>", lambda e: self.cv.yview_scroll(-3 if e.delta > 0 else 3, "units"))
        w.bind("<Button-4>", lambda e: self.cv.yview_scroll(-3, "units"))
        w.bind("<Button-5>", lambda e: self.cv.yview_scroll(3, "units"))


class AiPreview(tk.Toplevel):
    """AIに渡す中身(切り出し画像と prompt の文章)を、書き出す前に確かめる。

    on_ok(groups): チェックの付いた箇所だけの組を渡す。
    """

    def __init__(self, master, groups, pages, prompt_name, on_ok, viewer):
        super().__init__(master)
        self.title("AI相談セットの確認(まだ書き出していません)")
        _fit_window(self, 1280, 800)
        self.groups, self.pages, self.prompt_name = groups, pages, prompt_name
        self.on_ok, self.viewer = on_ok, viewer
        self.checks = [[tk.BooleanVar(self, True) for _ in g] for g in groups]
        self._built, self._titles, self._imgs = set(), {}, []

        ttk.Label(self, foreground="#7A3E00", justify="left",
                  text="ここに出る画像と文章が、そのまま外部のAIに渡る中身です。所有者名などが写っていないか確認し、"
                       "渡さない箇所はチェックを外してください。").pack(anchor="w", padx=8, pady=(8, 4))
        bt = ttk.Frame(self)
        bt.pack(side="bottom", fill="x", padx=8, pady=8)
        self.ok = RoundButton(bt, "この内容で出力…", self._accept)
        self.ok.pack(side="right")
        RoundButton(bt, "やめる", self.destroy).pack(side="right", padx=8)
        self.count = ttk.Label(bt, text="")
        self.count.pack(side="left")

        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=8)
        self.nb = ttk.Notebook(pw)
        pw.add(self.nb, weight=3)
        right = ttk.LabelFrame(pw, text="AIに渡す文章(このタブの prompt.txt)")
        pw.add(right, weight=2)
        self.text = tk.Text(right, wrap="char", width=36, font="TkTextFont", state="disabled")
        sy = ttk.Scrollbar(right, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.tabs = []
        for i, g in enumerate(groups):
            sc = Scroll(self.nb)
            self.tabs.append(sc)
            self.nb.add(sc, text=f"セット{i + 1}({len(g)}箇所)")
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._show(self.nb.index("current")))
        self._show(0)

    def _build(self, i):
        """タブを開いた時に、そのセットの画像を並べる。"""
        sc = self.tabs[i]
        for sp, var in zip(self.groups[i], self.checks[i]):
            box = ttk.Frame(sc.inner)
            box.pack(anchor="w", fill="x", padx=6, pady=(6, 2))
            cb = ttk.Checkbutton(box, variable=var, command=lambda i=i: self._refresh(i))
            cb.pack(anchor="w")
            self._titles[(i, len([k for k in self._titles if k[0] == i]))] = cb
            im = aiset.crop_spot(self.pages[sp.pid], sp.box)
            im.thumbnail((680, 360))
            ph = ImageTk.PhotoImage(im)
            self._imgs.append(ph)
            lab = ttk.Label(box, image=ph, relief="solid", cursor="hand2")
            lab.pack(anchor="w", padx=22)
            pg = self.pages[sp.pid]
            lab.bind("<Button-1>", lambda e, pg=pg, b=sp.box: self.viewer(pg, b))
            for w in (box, cb, lab):
                sc.bind_wheel(w)
        self._built.add(i)

    def _selected(self, i):
        """チェックの付いた箇所に、1からの番号を振り直す。"""
        out = []
        for sp, var in zip(self.groups[i], self.checks[i]):
            if var.get():
                out.append(sp)
                sp.sid = len(out)
        return out

    def _refresh(self, i):
        chosen = self._selected(i)
        for j, (sp, var) in enumerate(zip(self.groups[i], self.checks[i])):
            cb = self._titles.get((i, j))
            if cb:
                head = f"【{sp.sid}】" if var.get() else "(渡さない)"
                cb.configure(text=f"{head} 地番 {sp.parcel or '不明'}  理由: {sp.reason}")
        self.nb.tab(i, text=f"セット{i + 1}({len(chosen)}箇所)")
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", aiset.build_prompt(chosen, self.prompt_name) if chosen
                         else "(このセットは書き出しません)")
        self.text.configure(state="disabled")
        total = sum(v.get() for row in self.checks for v in row)
        self.count.configure(text=f"出力する箇所: {total} / {sum(len(g) for g in self.groups)}")

    def _show(self, i):
        if i not in self._built:
            self._build(i)
        self._refresh(i)

    def _accept(self):
        groups = [self._selected(i) for i in range(len(self.groups))]
        groups = [g for g in groups if g]
        if not groups:
            messagebox.showinfo("AI相談セット", "出力する箇所にチェックを入れてください。", parent=self)
            return
        self.on_ok(groups, self)


def register_glyph(master, dic, crop: Image.Image, source: str, done=None):
    """切り抜いた画像に正しい文字を付けて、辞書に登録する。"""
    dlg = tk.Toplevel(master)
    dlg.title("画像→文字を辞書に登録")
    show = crop.copy()
    show.thumbnail((420, 240))
    ph = ImageTk.PhotoImage(show)
    lab = ttk.Label(dlg, image=ph, relief="solid")
    lab.image = ph
    lab.pack(padx=12, pady=(12, 6))
    ttk.Label(dlg, text="この画像の正しい文字").pack()
    e = ttk.Entry(dlg, width=28, font="TkTextFont")
    e.pack(padx=12, pady=4)
    ttk.Label(dlg, justify="left", foreground="#7A3E00",
              text="1字か1語を、余白が少なくなるように囲むと探しやすくなります。\n"
                   "切り抜きは、このPCの辞書フォルダに残ります。").pack(padx=12)

    def save(_=None):
        if not e.get().strip():
            messagebox.showwarning("辞書に登録", "正しい文字を入れてください。", parent=dlg)
            return
        dic.add_glyph(crop, e.get(), source)
        dlg.destroy()
        if done:
            done()
    e.bind("<Return>", save)
    bf = ttk.Frame(dlg)
    bf.pack(pady=10)
    RoundButton(bf, "やめる", dlg.destroy).pack(side="left", padx=4)
    RoundButton(bf, "登録", save).pack(side="left", padx=4)
    e.focus_set()


class DictionaryWindow(tk.Toplevel):
    """辞書の登録内容を見て、修正・削除する。"""

    def __init__(self, master, dic):
        super().__init__(master)
        self.dic = dic
        self.title("辞書の登録内容")
        _fit_window(self, 1000, 640)
        top = ttk.Frame(self)
        top.pack(fill="x", padx=8, pady=8)
        ttk.Label(top, text="検索").pack(side="left")
        self.q = tk.StringVar(self)
        ttk.Entry(top, textvariable=self.q, width=30, font="TkTextFont").pack(side="left", padx=6)
        self.q.trace_add("write", lambda *a: self.fill())
        bt = ttk.Frame(self)
        bt.pack(side="bottom", fill="x", padx=8, pady=8)
        RoundButton(bt, "選んだ項目を修正…", self.edit).pack(side="left")
        RoundButton(bt, "選んだ項目を削除", self.delete).pack(side="left", padx=8)
        RoundButton(bt, "閉じる", self.destroy).pack(side="right")
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=8)
        self.words = self._tree("文字→文字", ("種類", "誤った読み", "正しい語", "回数", "覚えた元"),
                                (100, 220, 220, 60, 300))
        big = ttk.Style()
        big.configure("Glyph.Treeview", rowheight=64)
        self.imgs = self._tree("画像→文字", ("正しい文字", "登録した元"), (220, 420), tree=("画像", 240),
                               style="Glyph.Treeview")
        self._thumbs, self._keys = [], []
        self.fill()

    def _tree(self, label, cols, widths, tree=None, style="Treeview"):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text=label)
        tv = ttk.Treeview(f, columns=cols, show="tree headings" if tree else "headings", style=style)
        if tree:
            tv.heading("#0", text=tree[0])
            tv.column("#0", width=tree[1], stretch=False)
        for c, w in zip(cols, widths):
            tv.heading(c, text=c)
            tv.column(c, width=w)
        sy = ttk.Scrollbar(f, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sy.set)
        sy.pack(side="right", fill="y")
        tv.pack(fill="both", expand=True)
        tv.bind("<Double-1>", lambda e: self.edit())
        return tv

    def fill(self):
        q = self.q.get().strip()
        self.words.delete(*self.words.get_children())
        self.imgs.delete(*self.imgs.get_children())
        self._keys, self._thumbs = [], []
        for key, n in sorted(self.dic.rows.items()):
            kind, wrong, right = key
            vals = (KIND_LABEL.get(kind, kind), wrong, right, n,
                    self.dic.src.get(key, "") or ("初期登録" if self.dic.builtin(key) else ""))
            if q and not any(q in str(v) for v in vals):
                continue
            self.words.insert("", "end", iid=str(len(self._keys)), values=vals)
            self._keys.append(key)
        for c, v in OLD_NUMERALS:
            vals = ("旧字の数字", c, v, "", "初期登録")
            if not q or any(q in x for x in vals):
                self.words.insert("", "end", values=vals)
        for g in self.dic.glyph_list():
            if q and q not in g["right"] and q not in g["source"]:
                continue
            try:
                im = Image.open(g["path"])
                im.thumbnail((220, 56))
                ph = ImageTk.PhotoImage(im)
            except Exception:
                continue
            self._thumbs.append(ph)
            self.imgs.insert("", "end", iid=g["name"], image=ph, values=(g["right"], g["source"]))

    def _current(self):
        """(種類, キー)。初期登録は直せないので None。"""
        if self.nb.index("current") == 1:
            s = self.imgs.selection()
            return ("img", s[0]) if s else None
        s = self.words.selection()
        if not s:
            return None
        if not s[0].isdigit() or self.dic.builtin(self._keys[int(s[0])]):
            messagebox.showinfo("辞書", "初期登録の項目は、修正も削除もできません。", parent=self)
            return None
        return ("word", self._keys[int(s[0])])

    def delete(self):
        cur = self._current()
        if not cur or not messagebox.askyesno("辞書", "選んだ項目を削除しますか?", parent=self):
            return
        (self.dic.delete_glyph if cur[0] == "img" else self.dic.delete_word)(cur[1])
        self.fill()

    def edit(self):
        cur = self._current()
        if not cur:
            return
        kind, key = cur
        dlg = tk.Toplevel(self)
        dlg.title("辞書の項目を修正")
        fields = [("正しい文字", self.dic.glyphs[key]["right"])] if kind == "img" else \
            [("誤った読み(空欄可)", key[1]), ("正しい語", key[2])]
        ents = []
        for i, (label, value) in enumerate(fields):
            ttk.Label(dlg, text=label).grid(row=i, column=0, sticky="e", padx=6, pady=4)
            e = ttk.Entry(dlg, width=40, font="TkTextFont")
            e.insert(0, value)
            e.grid(row=i, column=1, padx=6, pady=4)
            ents.append(e)

        def save():
            if not ents[-1].get().strip():
                messagebox.showwarning("辞書", "正しい文字を入れてください。", parent=dlg)
                return
            if kind == "img":
                self.dic.edit_glyph(key, ents[0].get())
            else:
                self.dic.edit_word(key, ents[0].get(), ents[1].get())
            dlg.destroy()
            self.fill()
        RoundButton(dlg, "保存", save).grid(row=len(fields), column=1, sticky="e", padx=6, pady=8)
