# -*- coding: utf-8 -*-
r"""그림공방 내보내기 — 고른 그림을 올리기용 폴더 규격으로 모은다.

{data_root}\{작품}\export\{인물}\{번호}.webp   (성인 장면 = 확인된 검열본, 나머지 = 원본을 WebP 95로)
{data_root}\{작품}\export\manifest.json        {"인물/번호": {src, bytes, sha, time}}
이 폴더를 이미지 호스팅(예: ITIMG 의 {작품}/{인물}/ 폴더)에 그대로 올리면 된다. 올리기는 브라우저에서 따로.
"""
import hashlib
import io
import time
from pathlib import Path

from PIL import Image

from data import read, write


def export(prj, only_new=True):
    out = prj.dir / "export"
    man = read(out / "manifest.json", {})
    done, skipped = [], []
    for c, p in prj.people.items():
        for n in prj.scenes:
            if not prj.fits(p, prj.scenes[n]) or n in p.get("skip", []):
                continue
            src = prj.picked_path(c, n)
            if not src or not src.is_file():
                continue
            if prj.needs_censor(n):
                st = prj.cen_state(c, n)
                if st != "ok":
                    skipped.append({"c": c, "n": n, "why": {"": "검열 안 됨", "auto": "검열 확인 안 함", "stale": "고른 그림이 바뀜"}.get(st, st)})
                    continue
                data = (prj.dir / "censored" / c / f"{n}.webp").read_bytes()
            else:
                buf = io.BytesIO()
                Image.open(src).convert("RGB").save(buf, "WEBP", quality=95)
                data = buf.getvalue()
            key = f"{c}/{n}"
            sha = hashlib.sha256(data).hexdigest()
            # 같은 원본이라도 내용(sha)이 달라졌으면 다시 쓴다 — 내보낸 뒤 검열을 다시 저장한 경우
            if only_new and key in man and man[key].get("src") == src.name and man[key].get("sha") == sha and (out / c / f"{n}.webp").exists():
                continue
            (out / c).mkdir(parents=True, exist_ok=True)
            (out / c / f"{n}.webp").write_bytes(data)
            man[key] = {"src": src.name, "bytes": len(data), "sha": sha, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
            done.append(key)
    write(out / "manifest.json", man)
    prj.rescan_done()
    return {"done": len(done), "skipped": skipped, "total": len(man), "dir": str(out)}
