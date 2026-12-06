# -*- coding: utf-8 -*-
"""画面用の部品: 色つきの見出し札(タブ)+範囲、開くボタン、読み込み中の進行バー。"""
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

# 色の名前: (面, 明るい面, 縁)
PALETTE = {
    "parcel": ("#E8EBF0", "#F7F9FC", "#C3C9D3"),   # 霞ねず(地番)
    "rows": ("#E2EBF8", "#F6F9FE", "#B4C6E2"),     # 淡藍(転記表の行)
    "unread": ("#F8EFD8", "#FEFAF0", "#DECDA0"),   # 淡金(未読領域)
}


def _rgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, b, t):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


class Card(tk.Canvas):
    """見出し札と範囲を同じ淡い色で塗り、縁に少しツヤを付けた枠。

    tabs: [(キー, 見出し)] (キーは PALETTE のキー)。中身は self.body(キー) に置く。
    """
    PAD = 8
    S = 2                                           # 角をなめらかにするための描画倍率

    def __init__(self, master, tabs):
        bg = ttk.Style().lookup("TFrame", "background") or master.winfo_toplevel().cget("bg")
        super().__init__(master, highlightthickness=0, borderwidth=0, bg=bg, width=100, height=100)
        self._bg = tuple(v // 256 for v in self.winfo_rgb(bg))
        self.tabs = tabs
        self.current = tabs[0][0]
        base = tkfont.nametofont("TkDefaultFont")
        self.f_on = base.copy()
        self.f_on.configure(weight="bold")
        self.f_off = base
        self.th = self.f_on.metrics("linespace") + 14      # 見出し札の高さ
        st = ttk.Style()
        self.holder = tk.Frame(self, borderwidth=0)
        self._bodies = {}
        self._spans = []
        for key, label in tabs:
            face = PALETTE[key][0]
            st.configure(f"{key}.Card.TFrame", background=face)
            st.configure(f"{key}.Card.TLabel", background=face)
            self._bodies[key] = ttk.Frame(self.holder, style=f"{key}.Card.TFrame")
        x = 0
        for key, label in tabs:
            w = self.f_on.measure(label) + 40
            self._spans.append((x, x + w, key, label))
            x += w + 4
        self.tabs_width = x
        self._img = None
        self._win = self.create_window(self.PAD, self.th + self.PAD, anchor="nw", window=self.holder)
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<Motion>", lambda e: self.configure(cursor="hand2" if len(tabs) > 1 and self._at(e) else ""))
        self.select(self.current)

    def body(self, key):
        return self._bodies[key]

    def fit(self):
        """中身が収まる大きさを要求する(窓が広ければさらに広がる)。"""
        self.update_idletasks()
        w = max(b.winfo_reqwidth() for b in self._bodies.values())
        h = max(b.winfo_reqheight() for b in self._bodies.values())
        self.configure(width=max(self.tabs_width, min(w, 700) + 2 * self.PAD), height=h + self.th + 2 * self.PAD)

    def select(self, key):
        self.current = key
        for b in self._bodies.values():
            b.pack_forget()
        self.holder.configure(bg=PALETTE[key][0])
        self._bodies[key].pack(fill="both", expand=True)
        self._draw()

    def _at(self, e):
        if e.y > self.th:
            return None
        return next((k for x0, x1, k, _ in self._spans if x0 <= e.x <= x1), None)

    def _click(self, e):
        k = self._at(e)
        if k and k != self.current:
            self.select(k)

    def _draw(self):
        W, H = self.winfo_width(), self.winfo_height()
        if W < 20 or H < self.th + 20:
            return
        S, th, bg = self.S, self.th, self._bg
        im = Image.new("RGB", (W * S, H * S), bg)
        d = ImageDraw.Draw(im)

        def plate(box, face, hi, lo, grad, radius=8):
            x0, y0, x1, y1 = [v * S for v in box]
            mask = Image.new("L", (x1 - x0, y1 - y0), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, x1 - x0 - 1, y1 - y0 - 1), radius * S, fill=255)
            fill = Image.new("RGB", mask.size, face)
            fd = ImageDraw.Draw(fill)
            g = min(grad * S, mask.size[1])
            for i in range(g):                      # 上ほど明るい(ツヤ)
                fd.line((0, i, mask.size[0], i), fill=_mix(hi, face, i / max(1, g - 1)))
            im.paste(fill, (x0, y0), mask)
            d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius * S, outline=lo, width=2 * S)
            d.rounded_rectangle((x0 + 2 * S, y0 + 2 * S, x1 - 1 - 2 * S, y1 - 1 - 2 * S), (radius - 2) * S,
                                outline=_mix(face, (255, 255, 255), 0.85), width=S)

        # 選んでいない札(同じ色味を薄く)
        for x0, x1, k, _ in self._spans:
            if k != self.current:
                face, hi, lo = [_rgb(c) for c in PALETTE[k]]
                face = _mix(face, bg, 0.3)
                plate((x0, 5, x1, th + 12), face, face, _mix(lo, bg, 0.35), 1)
        face, hi, lo = [_rgb(c) for c in PALETTE[self.current]]
        plate((0, th, W, H), face, hi, lo, self.PAD)
        for x0, x1, k, _ in self._spans:
            if k == self.current:
                plate((x0, 0, x1, th + 12), face, (255, 255, 255), lo, th // 2 + 4)
                # 札と範囲のつなぎ目を消す
                d.rectangle(((x0 + 2) * S, (th - 1) * S, (x1 - 2) * S, (th + 13) * S), fill=face)
        self._img = ImageTk.PhotoImage(im.resize((W, H), Image.LANCZOS))
        self.delete("deco")
        self.create_image(0, 0, anchor="nw", image=self._img, tags="deco")
        for x0, x1, k, label in self._spans:
            on = k == self.current
            self.create_text((x0 + x1) // 2, th // 2 + (1 if on else 3), text=label, tags="deco",
                             font=self.f_on if on else self.f_off, fill="#1C2430" if on else "#5C6470")
        self.itemconfigure(self._win, width=max(1, W - 2 * self.PAD), height=max(1, H - th - 2 * self.PAD))


class RoundButton(tk.Canvas):
    """角の丸いボタン(白地・細い枠)。クリック、Space、Enter で実行する。"""
    S = 3
    FACE = {"normal": ("#FFFFFF", "#B9C0CB"), "hover": ("#EEF3FB", "#8FA6C8"), "press": ("#DCE6F6", "#7C95BB"),
            "on": ("#CFE0F7", "#3D6BB3")}

    def __init__(self, master, text, command=None, height=None):
        bg = ttk.Style().lookup("TFrame", "background") or master.winfo_toplevel().cget("bg")
        f = tkfont.nametofont("TkDefaultFont")
        w = f.measure(text) + 34
        h = height or f.metrics("linespace") + 18
        super().__init__(master, width=w, height=h, highlightthickness=0, borderwidth=0, bg=bg,
                         cursor="hand2", takefocus=1)
        self._bg = tuple(v // 256 for v in self.winfo_rgb(bg))
        self.text, self.command = text, command
        self._state, self._focus, self._imgs, self._on = "normal", False, {}, False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set("hover"), add="+")
        self.bind("<Leave>", lambda e: self._set("normal"), add="+")
        self.bind("<ButtonPress-1>", lambda e: self._set("press"))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", lambda e: self._focused(True))
        self.bind("<FocusOut>", lambda e: self._focused(False))
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())
        self._draw()

    def invoke(self):
        if self.command:
            self.command()

    def _set(self, state):
        self._state = state
        self._draw()

    def _focused(self, on):
        self._focus = on
        self._draw()

    def _release(self, e):
        inside = 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height()
        self._set("hover" if inside else "normal")
        if inside:
            self.invoke()

    def _draw(self):
        W = self.winfo_width() if self.winfo_width() > 1 else int(self["width"])
        H = self.winfo_height() if self.winfo_height() > 1 else int(self["height"])
        st = "on" if self._on and self._state == "normal" else self._state
        key = (W, H, st, self._focus)
        if key not in self._imgs:
            S = self.S
            face, line = [_rgb(c) for c in self.FACE[st]]
            if self._focus:
                line = _rgb("#3D6BB3")
            im = Image.new("RGB", (W * S, H * S), self._bg)
            ImageDraw.Draw(im).rounded_rectangle((S, S, (W - 1) * S, (H - 1) * S), 10 * S, fill=face,
                                                 outline=line, width=int(1.3 * S))
            self._imgs[key] = ImageTk.PhotoImage(im.resize((W, H), Image.LANCZOS))
        self.delete("all")
        self.create_image(0, 0, anchor="nw", image=self._imgs[key])
        self.create_text(W // 2, H // 2, text=self.text, font="TkDefaultFont", fill="#1C2430")


class RoundToggle(RoundButton):
    """入り・切りのある丸いボタン。入っている間は色を濃くする。variable は tk.BooleanVar。"""

    def __init__(self, master, text, variable, command=None):
        super().__init__(master, text, self._flip)
        self.variable, self.after_change = variable, command
        self._on = bool(variable.get())
        self._draw()

    def _flip(self):
        self.variable.set(not self.variable.get())
        self._on = bool(self.variable.get())
        self._draw()
        if self.after_change:
            self.after_change()


class DropButton(RoundButton):
    """クリックでも、マウスを乗せても、下に選択肢が開くボタン。"""
    _open_one = None

    def __init__(self, master, text, items, allowed=lambda: True):
        super().__init__(master, f"{text} ▾", command=self.open)
        self.items = items
        self.allowed = allowed
        self.pop = None
        self._away = 0
        self.bind("<Enter>", lambda e: self.open(), add="+")

    def open(self):
        if self.pop or not self.allowed():
            return
        if DropButton._open_one:
            DropButton._open_one.close()
        p = self.pop = tk.Toplevel(self)
        p.withdraw()
        p.overrideredirect(True)
        fr = tk.Frame(p, bg="#FFFFFF", highlightthickness=1, highlightbackground="#9AA6B8")
        fr.pack()
        for label, cmd in self.items:
            b = tk.Button(fr, text=label, anchor="w", relief="flat", borderwidth=0, bg="#FFFFFF",
                          activebackground="#E2EBF8", padx=14, pady=5, font="TkDefaultFont",
                          command=lambda c=cmd: self._run(c))
            b.pack(fill="x")
            b.bind("<Enter>", lambda e, w=b: w.configure(bg="#E2EBF8"))
            b.bind("<Leave>", lambda e, w=b: w.configure(bg="#FFFFFF"))
        p.geometry(f"+{self.winfo_rootx()}+{self.winfo_rooty() + self.winfo_height()}")
        p.deiconify()
        p.lift()
        p.bind("<Escape>", lambda e: self.close())
        DropButton._open_one = self
        self._away = 0
        self.after(120, self._watch)

    def _run(self, cmd):
        self.close()
        cmd()

    def _watch(self):
        """ボタンからも選択肢からもマウスが離れたら閉じる。"""
        if not self.pop:
            return
        x, y = self.winfo_pointerxy()
        inside = any(w.winfo_rootx() <= x < w.winfo_rootx() + w.winfo_width()
                     and w.winfo_rooty() - 2 <= y < w.winfo_rooty() + w.winfo_height() + 2
                     for w in (self, self.pop))
        self._away = 0 if inside else self._away + 1
        if self._away >= 4:
            self.close()
        else:
            self.after(120, self._watch)

    def close(self):
        if self.pop:
            self.pop.destroy()
            self.pop = None
        if DropButton._open_one is self:
            DropButton._open_one = None


class BusyBar(tk.Canvas):
    """読み込み中だけボタン群の上に重ねる進行バー。文はバーの中に出す。"""

    def __init__(self, master):
        super().__init__(master, highlightthickness=1, highlightbackground="#9AA6B8", borderwidth=0, bg="#FFFFFF",
                         width=1, height=1, cursor="watch")
        self.value, self.maximum, self.text = 0, 1, ""
        self.bind("<Configure>", lambda e: self._draw())

    def show(self, text):
        self.value, self.maximum, self.text = 0, 1, text
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lift(self)
        self._draw()

    def update_progress(self, value, maximum, text):
        self.value, self.maximum, self.text = value, max(1, maximum), text
        self._draw()

    def hide(self):
        self.place_forget()

    def _draw(self):
        W, H = self.winfo_width(), self.winfo_height()
        if W < 10:
            return
        self.delete("all")
        self.create_rectangle(0, 0, W * min(1, self.value / self.maximum), H + 2, fill="#BBD3F2", width=0)
        f = tkfont.nametofont("TkDefaultFont")
        t = self.text
        if f.measure(t) > W - 16:
            while t and f.measure(t + "…") > W - 16:
                t = t[:-1]
            t += "…"
        self.create_text(W // 2, H // 2 + 1, text=t, font=f, fill="#1C2430")
