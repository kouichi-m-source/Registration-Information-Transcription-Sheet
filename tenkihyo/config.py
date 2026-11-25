# -*- coding: utf-8 -*-
"""設定の保存と、データ置き場(辞書・プロンプト・作業用フォルダ)の場所。"""
import json
import os
import sys
from dataclasses import dataclass, asdict, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = APP_DIR / "data"


@dataclass
class Settings:
    engines_dir: str = str(APP_DIR / "engines")      # ndlocr-lite / ndlkotenocr-lite を置く場所
    engine_python: str = ""                           # OCR用Python(空なら今のPython)
    address_prefix: str = ""                          # 転記表B1に入れる所在(地番の前に付く。設定で入力)
    split_sep: str = "，"                             # 分筆・合筆の地番の区切り
    paint_cells: bool = False                         # 要確認セルを色付けするか(確度列は常に色付け)
    batch_size: int = 10                              # AI相談セット1回の件数
    page_dpi_max: int = 300                           # 取り込み時の最大解像度
    last_input_dir: str = ""
    last_output_dir: str = ""
    prompt_name: str = "標準"

    @classmethod
    def load(cls) -> "Settings":
        p = DATA_DIR / "settings.json"
        s = cls()
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            for k, v in d.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        except Exception:
            pass
        return s

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "settings.json").write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    def python(self) -> str:
        if self.engine_python:
            return self.engine_python
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            return str(exe.parent / "python.exe")      # 画面なし起動でも、エンジンは python.exe で動かす
        return sys.executable


def ensure_dirs() -> None:
    for sub in ("dict", "prompts", "work", "logs", "aiset"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)
