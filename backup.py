# -*- coding: utf-8 -*-
r"""그림공방 백업 — 고른 그림과 기록을 다른 폴더(클라우드 동기화 폴더 등)로 복사한다 (바뀐 것만).

기본 자리: config.backup_dir\{작품}\  (기본 {data_root}\_backup — 다른 드라이브나 OneDrive 폴더로 바꾸길 권한다)
  project.json · picks.json · picked\{인물}\{번호}.png(+.json) · censored\ · export\manifest.json · refs\base*.png
작품 설정 settings.backupDir 로 작품마다 바꿀 수도 있다. 서버가 한 시간마다, 그리고 내보내기 뒤에 돌린다.
"""
import shutil
import time
from pathlib import Path

DEFAULT_DIR = Path("_unset")
LAST = {}


def configure(cfg):
    global DEFAULT_DIR
    DEFAULT_DIR = Path(cfg["backup_dir"]) if cfg.get("backup_dir") else Path("_unset")


def copy_new(src, dst):
    if not src.is_file():
        return 0
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size == src.stat().st_size:
        return 0
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return 1


def backup(prj):
    root = Path(prj.data["settings"].get("backupDir") or DEFAULT_DIR)
    if root.name == "_unset":
        return {"time": "", "copied": 0, "dir": "백업 폴더가 설정되지 않았어요"}
    root = root / prj.id
    n = 0
    for f in ("project.json", "picks.json"):
        n += copy_new(prj.dir / f, root / f)
    for c, codes in prj.picks.items():
        for code, fname in codes.items():
            if not fname:
                continue
            src = prj.folder(c, int(code)) / fname
            n += copy_new(src, root / "picked" / c / f"{code}.png")
            n += copy_new(src.with_suffix(".json"), root / "picked" / c / f"{code}.json")
    for f in (prj.dir / "censored").glob("*/*"):
        if f.suffix in (".webp", ".json", ".png"):
            n += copy_new(f, root / "censored" / f.parent.name / f.name)
    n += copy_new(prj.dir / "export" / "manifest.json", root / "export" / "manifest.json")
    for f in (prj.dir / "refs").glob("*/base*.png"):
        n += copy_new(f, root / "refs" / f.parent.name / f.name)
    LAST[prj.id] = {"time": time.strftime("%Y-%m-%d %H:%M"), "copied": n, "dir": str(root)}
    return LAST[prj.id]
