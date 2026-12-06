# -*- coding: utf-8 -*-
"""AI相談セット。読めなかった箇所を番号つきで切り出し、1枚の画像に縦に並べ、プロンプトと回答欄をセットにする。
利用者が手動で AI(どのサービスでも可)に画像とプロンプトを渡し、返ってきた回答を貼り付ける/ファイルで取り込む。
AIの回答は確度「中」までで、人が承認して初めて「高」になる。"""
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

from PIL import Image, ImageDraw, ImageFont

from .config import DATA_DIR
from .model import Page, Parcel, Row
from .wareki import find_dates, parse_code

DEFAULT_PROMPT = """あなたは日本の土地登記簿・土地台帳(旧様式・手書きを含む)を読み取る専門家です。
添付画像は、登記簿(または土地台帳)の一部を切り出して、左上に番号(①②③…)を付け、縦に並べたものです。
{hint}
各番号について、記載されている内容を読み取り、下の「回答の書き方」だけで返してください。説明文は不要です。

【回答の書き方】(番号ごとに1ブロック。読めない文字は「?」、自信のない文字は「(?)」を後ろに付ける)
【1】
種別: 分筆 / 合筆 / 地目変更 / 所有権移転 / 所有権保存 / 表示変更 / 換地処分 / 地積変更 / その他 のどれか
日付: 原因または受付の年月日(和暦のまま。例 昭和43年7月5日)
内容: 地番(分筆・合筆なら関係する地番すべて)・地目・所有者の氏名や会社名など、そこに書かれている中身
自信: 高 / 中 / 低
備考: 読みにくかった箇所、判断の根拠など(なければ空欄)

【注意】
・数字は漢数字(壱弐参拾など)も含めて、見えたとおりに書き写す。推測で補わない。
・手書きの崩し字は、字形が似た候補があれば「A or B」の形で併記する。
・画像に無い情報は書かない。
"""

HOWTO = """【このセットの使い方】(箇所の数: {n})
■ AIに渡すもの(2つ)
  1. 画像 {img}   ← 画像を添付する
  2. prompt.txt の中身(文章)   ← 開いて全文をコピーし、AIのチャットに貼る
  ※ フォルダごと渡す必要はありません。set.json と answer.txt はこのアプリ用です。
■ アプリに取り込むもの
  ・AIが返した回答の文章(【1】【2】…の形)だけ
  ・取り込むとき、このセットのフォルダ(set.json がある所)を選ぶ。番号と元の箇所を結びつけるため
  ・回答は、アプリの貼り付け欄に貼るか、answer.txt に貼って保存し「テキストファイルから」で読み込む
■ 取り込み後
  AIの回答は確度「中」までです。画像と見比べて、人が承認すると「高」になります。
"""

KIND_MAP = [("分筆", "split"), ("合筆", "merge"), ("地目", "chimoku"), ("換地", "kanchi"),
            ("所有権移転", "owner"), ("所有権保存", "owner"), ("所有", "owner"), ("表示変更", "hyoji"),
            ("名称変更", "hyoji"), ("住所変更", "hyoji")]


@dataclass
class Spot:
    sid: int
    pid: str                 # ページ
    box: Optional[list]      # [x0,y0,x1,y1] (Noneはページ全体)
    parcel: str = ""
    rid: int = 0             # 既存の行を直す場合の行番号(0なら新規)
    reason: str = ""
    hint: str = ""


def _font(size):
    for p in ("C:/Windows/Fonts/meiryo.ttc", "C:/Windows/Fonts/YuGothM.ttc", "C:/Windows/Fonts/msgothic.ttc",
              "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


def crop_spot(page: Page, box, pad: int = 10) -> Image.Image:
    im = Image.open(page.image).convert("RGB")
    if box is None:
        return im
    x0, y0, x1, y1 = box
    W, H = im.size
    return im.crop((max(0, int(x0) - pad), max(0, int(y0) - pad), min(W, int(x1) + pad), min(H, int(y1) + pad)))


SHEET_W = 1400
SHEET_MAX_H = 4200


def _scale_for(w: int) -> float:
    if w > SHEET_W:
        return SHEET_W / w
    if w < 700:
        return min(3.0, 700 / w)
    return 1.0


def tile_height(page: Page, box) -> int:
    """切り出しを並べたときの高さ(ラベル込み)。セットに入る件数の見積もりに使う。"""
    try:
        W, H = Image.open(page.image).size
    except Exception:
        return 800
    if box is None:
        w, h = W, H
    else:
        w = max(1, min(W, int(box[2]) + 10) - max(0, int(box[0]) - 10))
        h = max(1, min(H, int(box[3]) + 10) - max(0, int(box[1]) - 10))
    return int(h * _scale_for(w)) + 48 + 12


def stack_image(crops: List[Image.Image], numbers: List[int], width: int = SHEET_W,
                max_h: int = SHEET_MAX_H) -> List[Image.Image]:
    """番号つきの切り出しを縦に並べて1枚にする。高さが max_h を超えるときだけ全体を縮小する。"""
    f = _font(34)
    tiles = []
    for im, n in zip(crops, numbers):
        r = _scale_for(im.size[0])
        im2 = im.resize((max(1, int(im.size[0] * r)), max(1, int(im.size[1] * r))), Image.LANCZOS)
        label_h = 48
        t = Image.new("RGB", (max(im2.size[0], 200), im2.size[1] + label_h), "white")
        d = ImageDraw.Draw(t)
        d.rectangle((0, 0, 110, label_h - 4), fill=(200, 30, 30))
        d.text((10, 4), f"【{n}】", fill="white", font=f)
        t.paste(im2, (0, label_h))
        d.rectangle((0, 0, t.size[0] - 1, t.size[1] - 1), outline=(150, 150, 150))
        tiles.append(t)
    w = max(t.size[0] for t in tiles)
    H = sum(t.size[1] + 12 for t in tiles)
    sh = Image.new("RGB", (w, H), "white")
    y = 0
    for t in tiles:
        sh.paste(t, (0, y))
        y += t.size[1] + 12
    if H > max_h * 1.25:                      # 1件だけで極端に大きい場合
        r = max_h * 1.25 / H
        sh = sh.resize((max(1, int(w * r)), int(H * r)), Image.LANCZOS)
    return [sh]


def load_prompt(name: str = "標準") -> str:
    p = DATA_DIR / "prompts" / f"{name}.txt"
    if p.exists():
        return p.read_text(encoding="utf-8")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(DEFAULT_PROMPT, encoding="utf-8")
    return DEFAULT_PROMPT


def build_prompt(spots: List[Spot], prompt_name: str = "標準") -> str:
    hints = [f"【{s.sid}】{s.hint}" for s in spots if s.hint]
    return load_prompt(prompt_name).replace("{hint}", ("参考情報:\n" + "\n".join(hints)) if hints else "")


def make_set(spots: List[Spot], pages: Dict[str, Page], set_dir: Path, prompt_name: str = "標準") -> dict:
    """1セット(複数の箇所)を作る。set_dir に 画像・prompt.txt・answer.txt・set.json を書く。"""
    set_dir = Path(set_dir)
    set_dir.mkdir(parents=True, exist_ok=True)
    crops = [crop_spot(pages[s.pid], s.box) for s in spots]
    sheets = stack_image(crops, [s.sid for s in spots])
    imgs = []
    for i, sh in enumerate(sheets, 1):
        p = set_dir / (f"images_{i}.png" if len(sheets) > 1 else "images.png")
        sh.save(p)
        imgs.append(str(p))
    prompt = build_prompt(spots, prompt_name)
    (set_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    (set_dir / "answer.txt").write_text("\n\n".join(f"【{s.sid}】\n種別:\n日付:\n内容:\n自信:\n備考:" for s in spots),
                                       encoding="utf-8")
    meta = {"spots": [asdict(s) for s in spots], "images": imgs}
    (set_dir / "使い方.txt").write_text(HOWTO.format(n=len(spots), img=Path(imgs[0]).name), encoding="utf-8")
    (set_dir / "set.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"dir": str(set_dir), "images": imgs, "prompt": prompt, "spots": spots}


def parse_answer(text: str) -> Dict[int, Dict[str, str]]:
    """【1】… のブロックを辞書にする。"""
    res: Dict[int, Dict[str, str]] = {}
    parts = re.split(r"【\s*([0-9０-９]+)\s*】", text or "")
    for i in range(1, len(parts) - 1, 2):
        n = int(parts[i].translate(str.maketrans("０１２３４５６７８９", "0123456789")))
        d = {}
        for line in parts[i + 1].splitlines():
            m = re.match(r"^\s*(種別|日付|内容|自信|備考)\s*[:：]\s*(.*)$", line)
            if m:
                d[m.group(1)] = m.group(2).strip()
        if any(d.values()):
            res[n] = d
    return res


def _to_code(s: str) -> str:
    s = (s or "").strip()
    if parse_code(s):
        return s
    d = find_dates(s)
    return d[0][0] if d else s


def answer_to_row(a: Dict[str, str], spot: Spot) -> Row:
    from .consistency import SEP
    from .textutil import find_parcels
    r = Row(date=_to_code(a.get("日付", "")), conf="中", approved=False, page=spot.pid,
            box=tuple(spot.box) if spot.box else None, source=f"AI回答 セット内【{spot.sid}】")
    kind = a.get("種別", "")
    body = a.get("内容", "")
    col = next((c for k, c in KIND_MAP if k in kind), "")
    ps = [p for p, _ in find_parcels(body)]
    if col == "split":
        if "から" in body and ps:
            r.meta["split_from"] = ps[0]
            r.split = f"{ps[0]}から"
        else:
            r.meta["split_targets"] = [p for p in ps if p != spot.parcel]
            r.split = SEP.join(ps) + "へ"
    elif col == "merge":
        r.merge = SEP.join(ps) + "を" if ps else body
        r.meta["merge_in"] = ps
    elif col in ("chimoku", "kanchi", "owner", "hyoji"):
        setattr(r, col, re.sub(r"^(地目|所有者|氏名|名称)\s*[:：]?", "", body).strip() or body)
    else:
        r.note = f"{kind} {body}".strip()
        r.flags.append("AIの回答の種別が転記表の列に当てはまらない")
    if "?" in body or "？" in body or "(?)" in body:
        r.flags.append("AIが読めなかった文字を含む")
    if a.get("自信") == "低":
        r.conf = "低"
    if a.get("備考"):
        r.note = (r.note + " " if r.note else "") + "AI備考: " + a["備考"]
    r.flags.append("AI回答。人の確認で「高」になります")
    return r


def apply_answers(parcels: Dict[str, Parcel], spots: List[Spot], answers: Dict[int, Dict[str, str]]) -> List[str]:
    """回答を反映する。既存の行が指定されていればその行を置き換え、なければ地番に行を追加する。"""
    log = []
    by_id = {s.sid: s for s in spots}
    for n, a in answers.items():
        s = by_id.get(n)
        if not s:
            log.append(f"【{n}】は今回のセットにありません")
            continue
        new = answer_to_row(a, s)
        p = parcels.get(s.parcel) or parcels.setdefault(s.parcel, Parcel(number=s.parcel))
        key = tuple(int(v) for v in s.box) if s.box else None
        tgt = next((r for r in p.rows if key and r.box and tuple(int(v) for v in r.box) == key
                    and r.page == s.pid), None)
        if tgt is None:
            tgt = next((r for r in p.rows if s.rid and r.rid == s.rid and r.page == s.pid), None)
        if tgt is not None:
            for k in ("date", "merge", "split", "chimoku", "kanchi", "owner", "hyoji", "note", "source", "conf", "meta"):
                setattr(tgt, k, getattr(new, k))
            tgt.flags = new.flags
            tgt.approved = False
            tgt.meta["keep"] = True
            log.append(f"【{n}】{s.parcel} の既存の行を更新(確度は中まで)")
        else:
            new.meta["keep"] = True
            p.rows.append(new)
            log.append(f"【{n}】{s.parcel} に行を追加(確度は中まで)")
    return log
