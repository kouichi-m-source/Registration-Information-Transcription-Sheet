# -*- coding: utf-8 -*-
"""現行登記簿(全部事項証明書)の解析。表題部と甲区だけを転記表の行にする。"""
import re
from typing import List, Tuple

from .model import Line, Page, Parcel, Row
from .textutil import clean_name, find_parcels, norm_hyphen
from .wareki import find_dates, norm

SEP = "，"


def _W(lines):
    ymax = max([l.y1 for l in lines] or [1])
    return max([l.x1 for l in lines if l.y0 < ymax * 0.9] or [1000])


def _rows_by_y(lines: List[Line], tol=10):
    return sorted(lines, key=lambda l: (l.y0, l.x0))


def _section_marks(lines: List[Line]):
    """[(y, 区分)]  表題部 / 甲区 / 乙区 / 共同担保目録 などの見出し位置。"""
    marks = []
    for l in lines:
        t = norm(l.text)
        if t.startswith("表題部"):
            marks.append((l.y0, "表題部"))
        elif "(甲区)" in t or ("所有権に関する事項" in t and t[:1] == "権") or t.startswith("権利部(甲"):
            marks.append((l.y0, "甲区"))
        elif "(乙区)" in t:
            marks.append((l.y0, "乙区"))
        elif t.startswith("共同担保目録") or t.startswith("所有権以外"):
            marks.append((l.y0, "他"))
    return sorted(marks)


def _is_footer(l: Line) -> bool:
    t = norm(l.text)
    return t.startswith("*") or t.startswith("＊") or "整理番号" in t or "これは登記記録に記録されている" in t


_HDR = re.compile(r"^(\d?地番|\d?地目|\d?地積m?2?|順位番号|登記の目的|受付年月日受付番号|受付年月日|権利者その他の事項|"
                  r"原因及びその日付(\[登記の日付\]|〔登記の日付〕)?)$")


def _is_header_row(t: str) -> bool:
    t = t.replace("(", "(").replace("〔", "[").replace("〕", "]")
    return bool(_HDR.match(t)) or t.endswith("全部事項証明書(土地)")


def collect_text_lines(pages: List[Page]):
    """ページ順に (page, line, section) を並べ、見出しで区分を切り替える。"""
    state = ""
    out = []
    for pg in pages:
        lines = [l for l in pg.lines if l.conf >= 0.3]
        marks = _section_marks(lines)
        for l in sorted(lines, key=lambda l: (l.y0, l.x0)):
            for y, s in marks:
                nt = norm(l.text)
                if abs(l.y0 - y) < 6 and (nt.startswith("表題部") or "(甲区)" in nt or "(乙区)" in nt
                                          or "所有権に関する事項" in nt or nt.startswith("共同担保")):
                    state = s
            if _is_footer(l):
                continue
            out.append((pg, l, state))
    return out


# ------------------------------------------------------------ 表題部
_BRACKET = re.compile(r"[〔\[［(（]?(?:昭和|平成|令和|大正|明治)[^〕\]］)）]*[〕\]］)）]?")


def parse_hyodai(items) -> Tuple[List[Row], List[str], str]:
    """表題部の行。items: [(page, line)]。戻り値 (rows, skipped, 所在)"""
    if not items:
        return [], [], ""
    lines = [l for _, l in items]
    W = _W(lines)
    xc = {"地番": 0.24 * W, "地目": 0.45 * W, "地積": 0.655 * W}
    address = ""
    for l in lines:
        t = norm(l.text)
        if t.startswith("所在"):
            address = ""
        if l.x0 < 0.24 * W and "所在" in t:
            pass
    for l in lines:
        if l.x0 > 0.15 * W and l.x0 < 0.5 * W and ("市" in l.text or "郡" in l.text) and "全部事項" not in l.text \
                and l.y0 < 400 and not address:
            address = norm(l.text)
    left = [l for l in lines if l.x0 < xc["地番"]]
    mid = [l for l in lines if xc["地番"] <= l.x0 < xc["地積"]]
    right = [l for l in lines if l.x0 >= xc["地積"]]
    # 見出し行(原因及びその日付 等)を除いた原因欄
    cause = [l for l in right if not _is_header_row(norm(l.text))]
    cause.sort(key=lambda l: (l.y0, l.x0))
    # 原因欄を「〔登記の日付〕」または「移記…平成X年」で区切って記載ごとにまとめる
    entries, cur = [], []
    for l in cause:
        t = norm(l.text)
        cur.append(l)
        if re.match(r"^[〔\[［]", t) and re.search(r"[〕\]］]$", t):
            entries.append(cur)
            cur = []
        elif re.match(r"^(昭和|平成|令和)\d+年\d+月\d+日$", t) and any("移記" in norm(c.text) for c in cur):
            entries.append(cur)
            cur = []
    if cur:
        entries.append(cur)
    # 地目の欄は、記載ごとの先頭行付近(y)にある
    chimoku_lines = [l for l in mid if re.search(r"[山田畑宅林原野池沼雑墓鉄井保境用堤塩牧水道溝]", norm(l.text))
                     and "地積" not in l.text and "地目" not in l.text and "余白" not in l.text and len(norm(l.text)) <= 8]
    rows, skipped = [], []
    for ent in entries:
        text = "".join(norm(l.text) for l in ent)
        y_top = min(l.y0 for l in ent)
        y_bot = max(l.y1 for l in ent)
        pg = items[0][0]
        for p, l in items:
            if l is ent[0]:
                pg = p
        if "移記" in text or "法務省令" in text or "余白" in text and len(text) < 6:
            skipped.append(text)
            continue
        dates = find_dates(text)
        cause_date = dates[0][0] if dates else ""
        reg_date = dates[-1][0] if len(dates) > 1 else ""
        row = Row(source=f"現行 {pg.pid}", page=pg.pid, conf="高",
                  box=(min(l.x0 for l in ent), y_top, max(l.x1 for l in ent), y_bot))
        row.date = cause_date or reg_date
        if not cause_date and reg_date:
            row.note = "原因日なし。登記の日付を採用"
        # 地目: この記載と同じ高さにある地目
        near = [c for c in chimoku_lines if y_top - 12 <= c.y0 <= y_bot + 4]
        # 先頭行に近いものを優先
        if near:
            near.sort(key=lambda c: abs(c.y0 - y_top))
            row.chimoku = norm(near[0].text)
        body = text
        if "分筆" in body:
            _fill_split(row, body)
        elif "合筆" in body:
            _fill_merge(row, body)
        elif "換地" in body:
            row.kanchi = _strip_dates(body)
        elif "地目変更" in body or row.chimoku:
            pass
        elif "錯誤" in body:
            row.note = "錯誤: " + body
            row.flags.append("錯誤の記載。遡って訂正が必要か確認")
        else:
            row.note = (row.note + " " if row.note else "") + body
        if not (row.chimoku or row.split or row.merge or row.kanchi):
            row.flags.append("転記先の列を判断できない記載")
            row.conf = "中"
        rows.append(row)
    for i, r in enumerate(rows):               # 表題部には順位番号がない。上から1,2,3として内部で持つ(出力には出ない)
        r.meta["order"] = str(i + 1)
    return rows, skipped, address


def _strip_dates(t: str) -> str:
    return re.sub(r"(昭和|平成|令和|大正|明治)\d+年\d+月\d+日|[〔〕]", "", t)


def _targets(body: str):
    return [p for p, _ in find_parcels(body)]


def _fill_split(row: Row, body: str):
    row.meta["kind"] = "split"
    if re.search(r"から分筆|より分筆|を分筆|分筆した|分筆により", body) and not re.search(r"に分筆", body):
        # 「123番2から分筆」=この地番は分かれてできた側
        ps = _targets(body.split("分筆")[0])
        row.meta["split_from"] = ps[0] if ps else ""
        row.split = (ps[0] + "から") if ps else "から"
        if not ps:
            row.flags.append("分筆元の地番を読み取れない")
    else:
        ps = _targets(body.split("分筆")[0])
        row.meta["split_targets"] = ps
        row.split = SEP.join(ps) + "へ" if ps else "へ"
        if not ps:
            row.flags.append("分筆先の地番を読み取れない")


def _fill_merge(row: Row, body: str):
    row.meta["kind"] = "merge"
    ps = _targets(body.split("合筆")[0])
    row.meta["merge_in"] = ps
    row.merge = SEP.join(ps) + ("を" if "を合筆" in body or "に合筆" not in body else "に") if ps else ""
    if "に合筆" in body:
        row.meta["merge_to"] = ps
    if not ps:
        row.flags.append("合筆の地番を読み取れない")


# ------------------------------------------------------------ 甲区
_NAME_SKIP = re.compile(r"^(原因|順位\d+番の登記を移記|余白|昭和|平成|令和|共有者|持分|所有者|会社法人等番号|法人番号|"
                        r"商号法人識別事項|受付|第\d+号)")


_LOOSE_NO = re.compile(r"^[\d\-ー一ｰ–—‐.,。、'’`|丨]{1,3}$")


def _fix_kabu(name: str, row: Row) -> str:
    """「株会社」のように「式」が落ちた読みを補正する(補正したら確認を促す)。"""
    if re.search(r"(?<!式)株会社", name):
        row.flags.append("「株式会社」の「式」が欠けていたため補正。資料で確認")
        if row.conf == "高":
            row.conf = "中"
        return re.sub(r"(?<!式)株会社", "株式会社", name)
    return name


def parse_koku(items) -> Tuple[List[Row], List[str]]:
    if not items:
        return [], []
    lines = [l for _, l in items]
    W = _W(lines)
    bx = (0.157 * W, 0.34 * W, 0.566 * W)    # 順位 | 目的 | 受付 | 権利者
    body = [(p, l) for p, l in items if not _is_header_row(norm(l.text)) and "(甲区)" not in norm(l.text)]
    # 順位番号の行 = 左端の「数字だけ」「付記N号」
    starts = []
    for p, l in body:
        t = norm(l.text)
        if l.x0 < bx[0] and (re.match(r"^\d{1,2}$", t) or re.match(r"^付記\d+号$", t)):
            starts.append((p, l))
        elif l.x0 < bx[0] and _LOOSE_NO.match(t) and "/" not in t:
            starts.append((p, l))          # 順位番号が「-」「9.」のように崩れて読まれた行(あとで中身を確かめる)
    rows, skipped = [], []
    prev_no = None
    for i, (p, s) in enumerate(starts):
        strict = bool(re.match(r"^\d{1,2}$", norm(s.text)) or re.match(r"^付記\d+号$", norm(s.text)))
        y0 = s.y0 - 8
        nxt = None
        for p2, s2 in starts[i + 1:]:
            if p2 is p:
                nxt = s2.y0 - 8
                break
        y1 = nxt if nxt else 99999
        blk = [l for p2, l in body if p2 is p and y0 <= l.y0 < y1 and l is not s]
        purpose = "".join(norm(l.text) for l in sorted(blk, key=lambda l: l.y0) if bx[0] <= l.x0 < bx[1])
        purpose = purpose.replace("余白", "")
        uketsuke = [l for l in sorted(blk, key=lambda l: l.y0) if bx[1] <= l.x0 < bx[2]]
        owner_col = sorted([l for l in blk if l.x0 >= bx[2]], key=lambda l: l.y0)
        dates = find_dates("".join(norm(l.text) for l in uketsuke))
        if not strict and not (purpose or dates or owner_col):
            continue                        # 中身のない雑音(順位番号らしき点・線)
        row = Row(source=f"現行 {p.pid}", page=p.pid, conf="高",
                  box=(s.x0, s.y0, max(l.x1 for l in blk + [s]), max(l.y1 for l in blk + [s])))
        row.date = dates[0][0] if dates else ""
        if not row.date:     # 受付が「余白」の行は、権利者欄の「○年○月○日登記」を使う
            for l in owner_col:
                tt = norm(l.text)
                if not tt.startswith("原因") and re.search(r"登記$", tt):
                    dd = find_dates(tt)
                    if dd:
                        row.date = dd[0][0]
                        break
        if not row.date:
            row.flags.append("受付年月日を読み取れない")
            row.conf = "低"
        if strict:
            row.meta["order"] = norm(s.text)
            m = re.match(r"^\d{1,2}$", norm(s.text))
            prev_no = int(norm(s.text)) if m else prev_no
        else:
            guess = str(prev_no + 1) if prev_no is not None else ""
            row.meta["order"] = guess
            prev_no = int(guess) if guess else prev_no
            row.flags.append(f"順位番号を読み取れない(「{norm(s.text)}」)。推定: {guess or '不明'}番")
            row.conf = "低"
        full = [l for l in uketsuke if re.match(r"^(昭和|平成|令和)\d+年\d+月\d+日", norm(l.text))]
        if len(full) > 1:
            row.flags.append("受付年月日が複数あります。別の記載が混ざっている可能性")
            row.conf = "低"
        row.meta["purpose"] = purpose
        otext = [norm(l.text) for l in owner_col]
        cause = next((t for t in otext if t.startswith("原因")), "")
        cd = find_dates(cause)
        if cd:
            row.meta["cause_date"] = cd[0][0]
        _fill_koku(row, purpose, owner_col, otext)
        rows.append(row)
    return rows, skipped


def _owner_name(owner_col: List[Line]) -> str:
    """権利者欄から氏名を拾う。「所有者 住所」の次の字下げされた行が名前。"""
    texts = [(l, norm(l.text)) for l in owner_col]
    idx = next((i for i, (l, t) in enumerate(texts) if t.startswith("所有者") or t.startswith("権利者")
                or t.startswith("共有者")), None)
    if idx is None:
        return ""
    base = texts[idx][0].x0
    names = []
    for l, t in texts[idx + 1:]:
        if re.match(r"^(原因|順位|会社法人|法人番号|商号|昭和|平成|令和|余白)", t):
            if names:
                break
            continue
        if "移記" in t or "規定" in t or re.match(r"^[0-9号]+$", t) or len(t) <= 1:
            continue      # 住所の折り返し(「号」など)
        if l.x0 >= base + 5 or not names:
            if re.search(r"(会社|組合|銀行|公社|公団|協会|法人|市|県|府|省|庁|[一-龥]{2,})", t):
                names.append(t)
    return clean_name("".join(names[:2])) if names else ""


def _fill_koku(row: Row, purpose: str, owner_col: List[Line], otext: List[str]):
    p = purpose
    if re.search(r"所有権(移転|保存)|所有権の登記|相続|売買|交換", p) and "抹消" not in p and "仮" not in p:
        name = _fix_kabu(_owner_name(owner_col), row)
        row.owner = name
        if not name:
            row.flags.append("所有者名を読み取れない")
            row.conf = "低"
        return
    if re.search(r"名義人(表示|名称|住所|氏名)変更|表示変更|名称変更|住所変更", p):
        tail = next((t for t in otext if t.startswith("商号法人識別事項") or t.startswith("名称") or t.startswith("氏名")), "")
        name = re.sub(r"^(商号法人識別事項|名称|氏名)", "", tail)
        row.hyoji = _fix_kabu(clean_name(name) or _owner_name(owner_col), row)
        if not row.hyoji:
            row.hyoji = p
            row.flags.append("変更後の名称を読み取れない")
            row.conf = "中"
        return
    # 工場財団・抹消・仮登記など転記表の列に入らない記載
    row.meta["skip"] = True
    row.note = p + (" / " + "".join(otext)[:60] if otext else "")


def snap_boxes(rows: List[Row], pages: List[Page]) -> None:
    """行の範囲(画像の枠)を、表の横罫線にそろえる。表題部は罫線で区切られた1行、権利部は罫線で区切られた
    1まとまり(付記登記は元の登記と同じまとまり)。文字の位置だけで決めると、見出しや欄外まで含んでしまうため。"""
    from . import layout
    by_page = {p.pid: p for p in pages}
    rules = {}
    for pid, pg in by_page.items():
        try:
            rules[pid] = layout.table_rules(pg.image)
        except Exception:
            rules[pid] = None
    groups = {}
    for r in rows:
        if r.page in rules and rules[r.page] and r.box:
            groups.setdefault(r.page, []).append(r)
    for pid, rs in groups.items():
        fx0, fx1, ys = rules[pid]
        kou = sorted([r for r in rs if "purpose" in r.meta], key=lambda r: r.box[1])
        for r in rs:
            if "purpose" in r.meta:
                continue
            yb = r.box[3]                    # 表題部: 最後の行(原因の日付)が入っている罫線の間
            above = [y for y in ys if y < yb - 4]
            below = [y for y in ys if y > yb - 4]
            if above and below and below[0] - above[-1] < 400:
                r.box = (fx0, above[-1], fx1, below[0])
        bands = {}
        for r in kou:
            y0 = r.box[1] + 8
            above = [y for y in ys if y <= y0]
            below = [y for y in ys if y > y0]
            top = above[-1] if above and y0 - above[-1] < 250 else r.box[1] - 8
            bot = below[0] if below else r.box[3] + 8
            bands.setdefault((top, bot), []).append(r)
        for (top, bot), members in bands.items():
            members.sort(key=lambda r: r.box[1])
            for i, r in enumerate(members):
                y0 = top if i == 0 else max(top, members[i].box[1] - 8)
                y1 = bot if i == len(members) - 1 else max(y0 + 10, members[i + 1].box[1] - 8)
                r.box = (fx0, int(y0), fx1, int(y1))
                if len(members) > 1:
                    r.meta["set"] = f"{int(top)}-{int(bot)}"


def parse_certificate(pages: List[Page]) -> Parcel:
    """同じ証明書(連続する現行登記簿ページ)を1地番として解析する。"""
    pages = [p for p in pages if not p.excluded]
    items = collect_text_lines(pages)
    hy = [(p, l) for p, l, s in items if s == "表題部"]
    kk = [(p, l) for p, l, s in items if s == "甲区"]
    parcel = Parcel(number=pages[0].parcel if pages else "")
    rows_h, skipped, address = parse_hyodai(hy)
    rows_k, _ = parse_koku(kk)
    parcel.address = address
    parcel.skipped = skipped
    parcel.pages = [p.pid for p in pages]
    for r in rows_h + rows_k:
        if r.meta.get("skip"):
            parcel.skipped.append(f"{r.date} {r.note}")
    parcel.rows = rows_h + rows_k
    try:
        snap_boxes(parcel.rows, pages)
    except Exception:
        pass
    return parcel
