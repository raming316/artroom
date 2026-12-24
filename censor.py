# -*- coding: utf-8 -*-
r"""그림공방 검열 — 두 YOLO 모델로 부위를 찾아 흰색으로 가린다. 손으로 고친 것(더하기 · 지우기 붓)도 같이 합친다.

저장: {data_root}\{작품}\censored\{인물}\
  {번호}.webp        가린 그림 (내보내기에 쓰는 것)
  {번호}.json        pick(고른 파일) · dets(찾은 조각, on/off) · dilate · checked · time
  {번호}_add.png     손으로 더 가린 곳 (흰 = 가림)
  {번호}_erase.png   손으로 가림을 지운 곳
  {번호}_mask.png    최종 마스크 (화면 겹쳐 보기용)
"""
import base64
import hashlib
import io
import json
import threading
import time
from pathlib import Path

import numpy as np
from PIL import Image

from data import LOCK, read, write

NAMES = [  # 모델마다 가릴 부위 이름 → 통일 이름 (config.censor_models 의 순서: 1 = nsfw-anime-xl, 2 = ntd11 v5)
    {"anus": "anus", "penis": "penis", "vagina": "pussy"},
    {"anus": "anus", "penis": "penis", "pussy": "pussy", "testicles": "testicles", "cross-section": "cross-section", "x-ray": "x-ray"},
]
MODELS = []   # [(파일 경로, 이름표)] — configure() 가 채운다


def configure(cfg):
    global MODELS, _models
    MODELS = [(Path(p), NAMES[min(i, len(NAMES) - 1)]) for i, p in enumerate(cfg.get("censor_models") or [])]
    _models = None
DEFAULT = {"thr": {"anus": 0.2, "penis": 0.2, "pussy": 0.2, "testicles": 0.25, "cross-section": 0.3, "x-ray": 0.3},
           "dilate": 14, "round": 9, "imgsz": 1280}
_models, _lock = None, threading.Lock()


def models():
    global _models
    with _lock:
        if _models is None:
            from ultralytics import YOLO
            _models = [(YOLO(str(p)), names) for p, names in MODELS if p.exists()]
    return _models


def _device():
    """NVIDIA GPU 가 있으면 cuda, 없으면 CPU (느리지만 된다)"""
    try:
        import torch
        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001
        return "cpu"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def detect(path, cfg):
    """조각 목록 [{id, model, cls, conf, poly:[[x,y]…], box:[x1,y1,x2,y2]}]"""
    out = []
    thr = {**DEFAULT["thr"], **cfg.get("thr", {})}
    ms = models()
    if not ms:
        raise RuntimeError("검열 모델 파일이 없어요 (설정 화면의 「검열 모델」을 확인하세요)")
    for mi, (m, names) in enumerate(ms):
        r = m.predict(str(path), conf=min(thr.values()), imgsz=int(cfg.get("imgsz", DEFAULT["imgsz"])), device=_device(),
                      retina_masks=True, verbose=False)[0]
        if r.masks is None:
            continue
        for k, b in enumerate(r.boxes):
            cls = names.get(r.names[int(b.cls)])
            conf = float(b.conf)
            if not cls or conf < thr.get(cls, 0.2):
                continue
            poly = r.masks.xy[k]
            if len(poly) < 3:
                continue
            out.append({"id": f"m{mi}_{k}", "model": mi, "cls": cls, "conf": round(conf, 3),
                        "poly": [[round(float(x), 1), round(float(y), 1)] for x, y in poly[::max(1, len(poly) // 120)]],
                        "box": [round(float(v)) for v in b.xyxy[0].tolist()], "on": True})
    return out


def poly_mask(size, dets):
    import cv2
    m = np.zeros((size[1], size[0]), np.uint8)
    for d in dets:
        if d.get("on", True):
            cv2.fillPoly(m, [np.array(d["poly"], np.int32)], 255)
    return m


def finish_mask(m, dilate, rnd):
    """넓히고(dilate) 가장자리를 둥글린다(round): 열기 · 닫기 + 흐림 뒤 문턱"""
    import cv2
    if dilate > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate * 2 + 1, dilate * 2 + 1))
        m = cv2.dilate(m, k)
    if rnd > 0:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (rnd * 2 + 1, rnd * 2 + 1))
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
        m = cv2.GaussianBlur(m, (rnd * 2 + 1, rnd * 2 + 1), 0)
        m = np.where(m >= 128, 255, 0).astype(np.uint8)
    return m


class Censor:
    def __init__(self, prj):
        self.prj = prj
        self.dir = prj.dir / "censored"

    def paths(self, c, n):
        d = self.dir / c
        return {k: d / f"{n}{s}" for k, s in (("webp", ".webp"), ("json", ".json"), ("add", "_add.png"), ("erase", "_erase.png"), ("mask", "_mask.png"))}

    def cfg(self):
        return {**DEFAULT, **self.prj.data["settings"].get("censor", {})}

    def run(self, c, n, redo=False):
        """자동 검열 한 장. 성인 장면이 아니면 아무것도 안 한다."""
        src = self.prj.picked_path(c, n)
        if not src or not src.is_file() or not self.prj.needs_censor(n):
            return None
        P = self.paths(c, n)
        meta = read(P["json"], {})
        if not redo and meta.get("pick") == src.name and meta.get("dets") is not None:
            return meta
        cfg = self.cfg()
        dets = detect(src, cfg)
        meta = {"pick": src.name, "source": sha(src.read_bytes()), "dets": dets, "dilate": cfg["dilate"], "round": cfg["round"],
                "checked": False, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
        for k in ("add", "erase"):          # 고른 그림이 바뀌었으면 손으로 고친 것은 버린다
            if P[k].exists():
                P[k].unlink()
        self.compose(c, n, meta)
        return meta

    def compose(self, c, n, meta):
        src = self.prj.picked_path(c, n)
        P = self.paths(c, n)
        im = Image.open(src).convert("RGB")
        m = poly_mask(im.size, meta["dets"])
        m = finish_mask(m, int(meta.get("dilate", 14)), int(meta.get("round", 9)))
        if P["add"].exists():
            m = np.maximum(m, np.array(Image.open(P["add"]).convert("L").resize(im.size)))
        if P["erase"].exists():
            m[np.array(Image.open(P["erase"]).convert("L").resize(im.size)) >= 128] = 0
        arr = np.array(im)
        arr[m >= 128] = (255, 255, 255)
        P["webp"].parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(arr).save(P["webp"], "WEBP", quality=95)
        Image.fromarray(np.dstack([np.full_like(m, 255)] * 3 + [m]), "RGBA").save(P["mask"])   # 알파 = 가림 (화면 겹쳐 보기용)
        meta["covered"] = int((m >= 128).sum())
        write(P["json"], meta)
        with LOCK:
            self.prj.cen[(c, n)] = meta
        return meta

    def update(self, c, n, b):
        """손으로 고친 것 반영: on {id: bool} · dilate · round · add/erase(base64 png) · clear · checked"""
        P = self.paths(c, n)
        meta = read(P["json"], None)
        if meta is None:
            meta = self.run(c, n)
            if meta is None:
                raise RuntimeError("검열할 그림이 없어요")
        for d in meta["dets"]:
            if d["id"] in b.get("on", {}):
                d["on"] = bool(b["on"][d["id"]])
        for k in ("dilate", "round"):
            if k in b:
                meta[k] = int(b[k])
        for k in ("add", "erase"):
            if b.get(k):
                P[k].write_bytes(base64.b64decode(b[k].split(",")[-1]))
        if b.get("clear"):
            for k in ("add", "erase"):
                if P[k].exists():
                    P[k].unlink()
        if "checked" in b:
            meta["checked"] = bool(b["checked"])
        return self.compose(c, n, meta)

    def state(self, c, n):
        P = self.paths(c, n)
        meta = read(P["json"], {})
        return {"meta": meta, "has_add": P["add"].exists(), "has_erase": P["erase"].exists(), "state": self.prj.cen_state(c, n)}
