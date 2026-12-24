# -*- coding: utf-8 -*-
"""그림공방 — ComfyUI(127.0.0.1:8188)에 그림을 주문하고 줄을 세운다.

줄 항목 = (작품, 인물, 번호, extra). extra 가 없으면 새로 뽑기, 있으면:
  {"vary": 파일, "denoise": 0.55}   비슷하게 더 (그 그림에서 img2img)
  {"face": 파일, "denoise": 0.45}   얼굴 다듬기 (얼굴만 잘라 다시 그려 붙임)
  {"seed": 123}                      시드 고정해서 다시 (프롬프트 고친 뒤 비교용)
"""
import json
import random
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from data import LOCK, build, build_ref, build_refgen, write

URL = "http://127.0.0.1:8188"
# 아래 경로는 config.apply() → configure() 가 config.json 으로 채운다
COMFY_DIR = Path("_unset")          # ComfyUI 포터블 폴더 (python_embeded\ · ComfyUI\)
COMFY_OUT = Path("_unset")          # Comfy 가 그림을 내놓는 곳: {data_root}\_comfy_out\artroom (start_comfy 가 --output-directory 로 준다)
COMFY_IN = Path("_unset")           # LoadImage 용 입력 폴더: {comfy_dir}\ComfyUI\input\artroom
LORAS = Path("_unset")              # {models_dir}\loras
MODELS_DIR = Path("_unset")
FACE_MODEL = Path("_unset")         # 얼굴 찾기 = 검열 모델 1(nsfw-anime-xl: female face · male face 클래스가 있다)
FREE_DIR = Path("_unset")           # 자유 뽑기 결과: {data_root}\_free
_face = None


def configure(cfg):
    global COMFY_DIR, COMFY_OUT, COMFY_IN, LORAS, MODELS_DIR, FACE_MODEL, FREE_DIR
    COMFY_DIR = Path(cfg["comfy_dir"]) if cfg.get("comfy_dir") else Path("_unset")
    COMFY_IN = COMFY_DIR / "ComfyUI" / "input" / "artroom"
    MODELS_DIR = Path(cfg["models_dir"]) if cfg.get("models_dir") else COMFY_DIR / "ComfyUI" / "models"
    LORAS = MODELS_DIR / "loras"
    FACE_MODEL = Path(cfg["censor_models"][0]) if cfg.get("censor_models") else Path("_unset")
    root = Path(cfg["data_root"]) if cfg.get("data_root") else Path("_unset")
    COMFY_OUT = root / "_comfy_out" / "artroom"
    FREE_DIR = root / "_free"


def api(path, data=None, timeout=30):
    req = urllib.request.Request(URL + path, json.dumps(data).encode() if data is not None else None,
                                 {"Content-Type": "application/json"}, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def alive():
    try:
        api("/system_stats", timeout=3)
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


# 속도 실행 인자 (같은 시드 시험: 30.8초 → 27.9초, 약 10%. 그림은 미세하게 달라지나 품질 차이 없음).
# --disable-dynamic-vram 은 Comfy 0.49 에서 "곧 없앤다"는 경고가 있어, 인자 때문에 안 켜지면 인자 없이 한 번 더 켠다.
COMFY_FLAGS = ["--fast", "--disable-dynamic-vram"]


def start_comfy():
    if alive():
        return "이미 켜져 있어요"
    if not (COMFY_DIR / "ComfyUI" / "main.py").is_file():
        return "켜지지 않아요 (설정의 ComfyUI 폴더를 확인하세요)"
    log_dir = Path(__file__).resolve().parent / "log"
    log_dir.mkdir(exist_ok=True)
    for flags in (COMFY_FLAGS, []) if COMFY_FLAGS else ([],):
        # 표준 출력을 로그 파일로 넘긴다 (출력 없이 떼어 띄우면 Comfy 0.49 가 안 뜨는 일이 있었다)
        log = open(log_dir / "comfy.log", "a", encoding="utf-8", errors="replace")  # noqa: SIM115
        proc = subprocess.Popen([str(COMFY_DIR / "python_embeded" / "python.exe"), "-s", "ComfyUI/main.py", "--windows-standalone-build",
                                 "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch", "--output-directory", str(COMFY_OUT.parent), *flags],
                                cwd=COMFY_DIR, close_fds=True, stdout=log, stderr=subprocess.STDOUT,  # 앱이 꺼져도 Comfy는 살아 있게 완전히 떼어서 띄운다
                                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS)
        for _ in range(90):
            time.sleep(2)
            if alive():
                return "켰어요" + (" (속도 인자 없이)" if not flags and COMFY_FLAGS else "")
            if proc.poll() is not None:      # 인자 때문에 바로 죽었으면 인자 없이 다시
                break
    return "켜지지 않아요 (log\\comfy.log 를 보세요)"


def loras():
    return sorted(f.name for f in LORAS.glob("*.safetensors")) if LORAS.is_dir() else []


def models():
    d = MODELS_DIR / "diffusion_models"
    return sorted(f.name for f in d.glob("*.safetensors")) if d.is_dir() else []


def s_nude(prj, n):
    return bool(n in prj.scenes and prj.scenes[n].get("nude"))


def find_face(path):
    """가장 자신 있는 얼굴 하나 → 정사각 상자 (x, y, s). 없으면 None"""
    global _face
    if _face is None:
        from ultralytics import YOLO
        _face = YOLO(str(FACE_MODEL))
    from PIL import Image
    W, H = Image.open(path).size
    # CPU 로 돌린다(1~2초). GPU 로 돌리면 이 프로세스가 VRAM 1~2GB 를 계속 쥐고 있어서 — 「얼굴」을 여러 명 연달아 누르면 ref_face.py 가
    # 대여섯 개 떠서 Comfy 가 저VRAM 모드로 떨어져 한 단계 100초까지 느려진다. 서버 프로세스도 마찬가지.
    r = _face.predict(str(path), conf=0.3, imgsz=1024, device="cpu", verbose=False)[0]
    faces = [(float(b.conf), b.xyxy[0].tolist()) for b in r.boxes if r.names[int(b.cls)] in ("female face", "male face")]
    if not faces:
        return None
    _, (x1, y1, x2, y2) = max(faces)
    s = int(min(max(x2 - x1, y2 - y1) * 1.7, W, H))
    s -= s % 8
    x = int(min(max((x1 + x2) / 2 - s / 2, 0), W - s))
    y = int(min(max((y1 + y2) / 2 - s / 2, 0), H - s))
    return x, y, s


def to_input(src, name=None):
    """후보·참고 파일을 Comfy 입력 폴더로 복사 (LoadImage 용). name 을 주면 그 이름으로 (참고 그림은 모두 base.png 라 겹친다)"""
    COMFY_IN.mkdir(parents=True, exist_ok=True)
    dst = COMFY_IN / (name or src.name)
    if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    return "artroom/" + dst.name


def ref_nodes(g, prj, c, model, partner=None, nude=False, duo=None):
    """참고 그림(SnapRef) 노드를 끼운다. partner 가 있으면 두 사람 동시 참조. nude 면 설명문에서 옷을 뺀다(옷이 안 벗겨지는 문제)
    duo: "solo" = 참고는 한 장이지만 two_characters 를 켠다(「참고는 두 사람 중 한 명, 다른 한 명은 프롬프트가 설명」 — 상대 옷 번짐 대응)
         "cap"  = partner 가 있어도 이 인물의 설명문을 비우지 않는다"""
    r = build_ref(prj, c, nude)
    if not r:
        return model, None
    g["30"] = {"class_type": "LoadImage", "inputs": {"image": to_input(r["path"], f"ref_{prj.id}_{c}.png")}}
    sr = {"model": model, "clip": ["2", 0], "vae": ["3", 0], "image": ["30", 0], "adapter": r["adapter"], "mode": r["mode"],
          "ref_in_uncond": False, "ref_megapixels": 1.0, "strength": r["strength"], "ref_caption": r["caption"], "fidelity": r["fidelity"],
          "two_characters": False, "multi_layout": "separate", "use_batch": False, "weight_1": 1.0, "weight_2": 1.0}
    info = {"ref": r["path"].name, "refW": r["strength"], "refMode": r["mode"], "refNude": bool(nude)}
    if duo:
        info["duo"] = duo
    if partner:
        r2 = build_ref(prj, partner, nude)
        if r2:
            g["32"] = {"class_type": "LoadImage", "inputs": {"image": to_input(r2["path"], f"ref_{prj.id}_{partner}.png")}}
            sr["image_2"], sr["two_characters"] = ["32", 0], True
            if duo != "cap":
                sr["ref_caption"] = ""          # 두 사람일 땐 설명문이 한 사람만 가리켜 헷갈리게 한다
            info["partner"] = partner
    elif duo == "solo":
        sr["two_characters"] = True             # 참고 한 장 + 프롬프트의 다른 한 명
    g["31"] = {"class_type": "SnapRef", "inputs": sr}
    return ["31", 0], info


def model_name(cfg, alt=False):
    """alt 면 보조(base) 모델, 아니면 기본(Turbo) 모델"""
    return cfg.get("altModel" if alt else "model") or "anima-base-v1.0.safetensors"


def base_graph(prj, c, n, pos, neg, partner=None, with_ref=True, no_person=False, alt=False, lora=None, duo=None):
    """lora=(이름, 세기) 를 주면 설정의 하우스 LoRA 대신 그걸 건다 (이름이 "" 면 LoRA 없이). 자유 뽑기에서 LoRA 를 바꿔 볼 때"""
    cfg, p = prj.data["settings"], (prj.people[c] if c in prj.people and not no_person else {})
    g = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": model_name(cfg, alt), "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": pos}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": neg}},
    }
    model = ["1", 0]
    lname, lw = (cfg.get("lora"), cfg.get("loraW", 1.0)) if lora is None else lora
    if lname:
        g["4"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": lname, "strength_model": float(lw)}}
        model = ["4", 0]
    if p.get("lora"):
        g["5"] = {"class_type": "LoraLoaderModelOnly", "inputs": {"model": model, "lora_name": p["lora"], "strength_model": float(p.get("loraW", 0.8))}}
        model = ["5", 0]
    rinfo = None
    if with_ref and c in prj.people:
        nude = bool(n in prj.scenes and prj.scenes[n].get("nude"))   # 알몸 장면: 설명문에서 옷을 뺀다 (자유 뽑기·참고 만들기는 n=-1 → 옷 포함)
        model, rinfo = ref_nodes(g, prj, c, model, partner, nude, duo)
    rinfo = rinfo or {}
    rinfo["model"] = model_name(cfg, alt)
    return g, model, rinfo


def free_graph(prj, extra, seed):
    """자유 뽑기: 단부루 태그를 그대로, 하우스 설정(품질·발동어·그림체·부정)만 깔아서. ref 에 인물 코드를 주면 그 참고 그림을 읽는다"""
    from data import drop, join, tags
    cfg = prj.data["settings"]
    fr = extra["free"]
    ref = fr.get("ref") or ""
    use_ref = bool(ref) and prj.ref_active(ref)
    style = drop(cfg["style"], set(tags(cfg.get("refDrop", "")))) if use_ref else cfg["style"]
    nsfw = bool(fr.get("nsfw"))
    # LoRA 바꿔 뽑기: fr.lora 가 없으면 설정의 그림체 LoRA, "none" 이면 LoRA 없이(발동어도 뺀다), 그 밖엔 그 파일을 fr.loraW 세기로
    lora = None
    trigger = cfg["trigger"] if cfg.get("lora") else ""
    if fr.get("lora"):
        lname = "" if fr["lora"] == "none" else fr["lora"]
        lora = (lname, float(fr.get("loraW", cfg.get("loraW", 1.0))))
        if not lname:
            trigger = ""
    pos = join(cfg["quality"], "" if nsfw else "safe", fr.get("prompt", ""), trigger, style)
    neg = join(cfg["negative"], fr.get("negative", ""), "" if nsfw else "nsfw, nude")
    alt = bool(fr.get("alt"))
    g, model, rinfo = base_graph(prj, ref if use_ref else "", -1, pos, neg, with_ref=use_ref, no_person=not use_ref, alt=alt, lora=lora)
    w, h = fr.get("size") or [int(cfg["size"]), int(cfg["size"])]
    g["8"] = {"class_type": "EmptyLatentImage", "inputs": {"width": int(w), "height": int(h), "batch_size": 1}}
    g["9"] = sampler(cfg, model, ["8", 0], seed, steps=fr.get("steps"), alt=alt)
    g["10"] = {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}}
    g["11"] = {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": "artroom/free"}}
    return g, pos, neg, {"free": True, "prompt": fr.get("prompt", ""), "size": [int(w), int(h)], "refWho": fr.get("refWho", "") if use_ref else "",
                         "freeLora": (lora[0] or "없음") if lora else cfg.get("lora", ""), "freeLoraW": lora[1] if lora else cfg.get("loraW", 1.0), "alt": alt, **rinfo}


def sampler(cfg, model, latent, seed, denoise=1.0, steps=None, alt=False):
    """alt 면 보조 모델의 단계·CFG(altSteps · altCfg)"""
    st = steps or (cfg.get("altSteps", 30) if alt else cfg["steps"])
    cf = cfg.get("altCfg", 4.5) if alt else cfg["cfg"]
    return {"class_type": "KSampler", "inputs": {"model": model, "positive": ["6", 0], "negative": ["7", 0], "latent_image": latent,
                                                 "seed": seed, "steps": int(st), "cfg": float(cf),
                                                 "sampler_name": cfg["sampler"], "scheduler": cfg["scheduler"], "denoise": float(denoise)}}


def graph(prj, c, n, seed, extra=None):
    """새로 뽑기 · 비슷하게 더 · 얼굴 다듬기 · 전신 참고 만들기 그래프"""
    cfg = prj.data["settings"]
    extra = extra or {}
    if extra.get("free"):                     # 자유 뽑기
        return free_graph(prj, extra, seed)
    if extra.get("ref"):                      # 전신 참고 그림 만들기 (지금 참고가 있으면 그것도 읽어 이어 그린다) — 품질 우선이라 보조(base) 모델
        pos, neg = build_refgen(prj, c)
        g, model, rinfo = base_graph(prj, c, n, pos, neg, alt=True)
        w, h = cfg.get("refSize", [1024, 1536])
        g["8"] = {"class_type": "EmptyLatentImage", "inputs": {"width": int(w), "height": int(h), "batch_size": 1}}
        g["9"] = sampler(cfg, model, ["8", 0], seed, alt=True)
        g["10"] = {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}}
        g["11"] = {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": f"artroom/{prj.id}_{c}_ref"}}
        return g, pos, neg, {"refgen": True, **rinfo}
    s = prj.scenes[n]
    partner = s.get("per", {}).get(c, {}).get("partner") or s.get("partner") or None
    pos, neg = build(prj, c, n)
    if extra.get("add"):                      # 이번 뽑기에만 덧붙이는 태그(다시 뽑을 때 강조용 — 장면·인물 설정은 건드리지 않는다). pos 는 이미 변환됐으니 join 에 다시 넣지 않는다
        from data import conv
        pos = pos + ", " + conv(extra["add"])
    duo = extra.get("duo") or s.get("duo")
    if partner and duo == "cap" and s.get("bind", True) and not s.get("nude") and partner in prj.people:   # 2인 참조(F 방식): 옷 주인을 문장으로
        from data import bind_sentence
        pos = pos + ", " + bind_sentence(prj.people[c], prj.people[partner])
    prefix = f"artroom/{prj.id}_{c}_{n}"
    from data import scene_needs_alt
    alt = bool(extra.get("alt")) or scene_needs_alt(prj, c, n)    # 「보조 모델로」 또는 altFor 태그가 든 장면
    if extra.get("face"):
        src = prj.folder(c, n) / extra["face"]
        box = find_face(src)
        if not box:
            raise RuntimeError("얼굴을 찾지 못했어요")
        x, y, s = box
        p = prj.people[c]
        # 얼굴용 프롬프트: 장면 말 대신 얼굴 말 (참고가 켜져 있으면 외모는 참고가 준다)
        from data import drop, join, tags, eye_tags, face_scene, scene_hides_eyes, drop_eye_tags
        ref_on = prj.ref_active(c)
        style = drop(cfg["style"], set(tags(cfg.get("refDrop", "")))) if ref_on else cfg["style"]
        # 장면의 표정 태그(face_scene)를 같이 줘야 다듬은 얼굴이 원래 표정을 지킨다; 참고가 켜져 있어도 눈 색 태그는 남긴다
        looks, tone, fstyle, detail = (eye_tags(p["looks"]) if ref_on else p["looks"]), p.get("tone", ""), style, "detailed face, detailed eyes"
        if scene_hides_eyes(prj, c, n):       # 눈 감는 장면은 build() 와 같이 눈 태그를 전부 뺀다 (안 빼면 다듬은 얼굴이 눈을 뜬다)
            looks, tone, fstyle, detail = drop_eye_tags(looks), drop_eye_tags(tone), drop_eye_tags(style), "detailed face"
        pos = join(cfg["quality"], "" if s_nude(prj, n) else "safe", "1boy, solo, male focus" if p["sex"] == "m" else "1girl, solo", cfg["trigger"] if cfg.get("lora") else "",
                   p.get("ltrig", "") if p.get("lora") else "", looks, tone, face_scene(prj, c, n),
                   "1.3::face focus, close-up::, " + detail, fstyle)
        g, model, rinfo = base_graph(prj, c, n, pos, neg, alt=True)          # 얼굴 다듬기는 보조(base) 모델로
        feather = max(8, s // 12)
        g.update({
            "20": {"class_type": "LoadImage", "inputs": {"image": to_input(src)}},
            "21": {"class_type": "ImageCrop", "inputs": {"image": ["20", 0], "width": s, "height": s, "x": x, "y": y}},
            "22": {"class_type": "ImageScale", "inputs": {"image": ["21", 0], "upscale_method": "lanczos", "width": 1024, "height": 1024, "crop": "disabled"}},
            "23": {"class_type": "VAEEncode", "inputs": {"pixels": ["22", 0], "vae": ["3", 0]}},
            "9": sampler(cfg, model, ["23", 0], seed, extra.get("denoise", 0.45), alt=True),
            "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}},
            "24": {"class_type": "ImageScale", "inputs": {"image": ["10", 0], "upscale_method": "lanczos", "width": s, "height": s, "crop": "disabled"}},
            "25": {"class_type": "SolidMask", "inputs": {"value": 1.0, "width": s, "height": s}},
            "26": {"class_type": "FeatherMask", "inputs": {"mask": ["25", 0], "left": feather, "top": feather, "right": feather, "bottom": feather}},
            "27": {"class_type": "ImageCompositeMasked", "inputs": {"destination": ["20", 0], "source": ["24", 0], "x": x, "y": y, "resize_source": False, "mask": ["26", 0]}},
            "11": {"class_type": "SaveImage", "inputs": {"images": ["27", 0], "filename_prefix": prefix + "_face"}},
        })
        return g, pos, neg, {"face": extra["face"], "box": [x, y, s], "denoise": extra.get("denoise", 0.45), **rinfo}
    g, model, rinfo = base_graph(prj, c, n, pos, neg, partner, alt=alt, duo=duo)   # duo 는 extra(시험) 또는 장면 설정
    if extra.get("vary"):
        src = prj.folder(c, n) / extra["vary"]
        g.update({
            "20": {"class_type": "LoadImage", "inputs": {"image": to_input(src)}},
            "23": {"class_type": "VAEEncode", "inputs": {"pixels": ["20", 0], "vae": ["3", 0]}},
            "9": sampler(cfg, model, ["23", 0], seed, extra.get("denoise", 0.55), alt=alt),
        })
        info = {"vary": extra["vary"], "denoise": extra.get("denoise", 0.55)}
    else:
        g["8"] = {"class_type": "EmptyLatentImage", "inputs": {"width": int(cfg["size"]), "height": int(cfg["size"]), "batch_size": 1}}
        g["9"] = sampler(cfg, model, ["8", 0], seed, alt=alt)
        info = {"seedFixed": True} if "seed" in extra else {}
    if extra.get("add"):
        info["add"] = extra["add"]
    if alt:
        info["alt"] = True
    g["10"] = {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}}
    g["11"] = {"class_type": "SaveImage", "inputs": {"images": ["10", 0], "filename_prefix": prefix}}
    return g, pos, neg, {**info, **rinfo}


class Queue:
    """한 번에 한 장씩 Comfy에 보낸다. 항목 = (작품, 인물, 번호, extra)"""

    def __init__(self):
        self.items, self.log, self.current, self.paused, self.err = [], [], None, False, ""
        self.hold = False                   # 학습 중 자동 멈춤
        self.done_count = 0
        threading.Thread(target=self.run, daemon=True).start()

    def add(self, prj, pairs, dup=False, extra=None):
        with LOCK:
            have = {(x[0], x[1], x[2]) for x in self.items if not x[3]}
            new = [(prj.id, c, n, extra) for c, n in pairs if dup or extra or (prj.id, c, n) not in have]
            self.items += new
        return len(new)

    def clear(self):
        with LOCK:
            self.items.clear()

    def state(self):
        with LOCK:
            return {"waiting": len(self.items), "current": self.current, "paused": self.paused, "hold": self.hold, "done": self.done_count,
                    "err": self.err, "log": self.log[-30:], "comfy": alive()}

    def run(self):
        from data import PROJECTS
        last_start = 0
        while True:
            if self.paused or self.hold or not self.items:
                time.sleep(1)
                continue
            if not alive():                     # 줄에 일이 있는데 Comfy가 꺼져 있으면 알아서 켠다 (2분에 한 번만 시도)
                if time.time() - last_start > 120:
                    last_start = time.time()
                    self.err = "ComfyUI를 켜는 중…"
                    msg = start_comfy()
                    self.err = "" if alive() else "ComfyUI " + msg
                time.sleep(3)
                continue
            with LOCK:
                pid, c, n, extra = self.items.pop(0)
            prj = PROJECTS.get(pid)
            if not prj:
                continue
            kind = ("자유" if extra and extra.get("free") else "참고" if extra and extra.get("ref") else "얼굴" if extra and extra.get("face")
                    else "변주" if extra and extra.get("vary") else "")
            self.current = {"project": pid, "who": c, "code": n, "kind": kind, "t0": time.time()}
            try:
                self.one(prj, c, n, extra)
                self.err = ""
            except Exception as e:  # noqa: BLE001  한 장 실패로 줄이 멈추지 않게
                self.err = f"{c} {n}: {str(e)[:300]}"
                self.log.append({"t": time.strftime("%H:%M:%S"), "who": c, "code": n, "ok": False, "msg": str(e)[:200]})
                time.sleep(3)
            self.current = None

    def one(self, prj, c, n, extra=None):
        if not alive():
            raise RuntimeError("ComfyUI가 꺼져 있어요")
        seed = int(extra["seed"]) if extra and "seed" in extra else random.randrange(1, 2**31)
        g, pos, neg, info = graph(prj, c, n, seed, extra)
        try:
            pid = api("/prompt", {"prompt": g})["prompt_id"]
        except urllib.error.HTTPError as e:
            raise RuntimeError(e.read().decode("utf-8", "replace")[:300])
        t0 = time.time()
        while True:
            h = api(f"/history/{pid}")
            if pid in h:
                break
            time.sleep(0.5)
        st = h[pid]["status"]
        if st["status_str"] != "success":
            raise RuntimeError(json.dumps(st.get("messages"), ensure_ascii=False)[-300:])
        outs = [o for v in h[pid]["outputs"].values() for o in v.get("images", [])]
        if not outs:
            raise RuntimeError("그림이 나오지 않았어요")
        src = COMFY_OUT.parent / outs[0].get("subfolder", "") / outs[0]["filename"]
        tag = "f" if info.get("face") else "v" if info.get("vary") else ""
        name = time.strftime("%Y%m%d-%H%M%S") + f"_{seed}{tag}.png"
        dst = (FREE_DIR / name) if info.get("free") else (prj.ref_dir(c) / "cands" / name) if info.get("refgen") else (prj.folder(c, n) / name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not src.is_file():
            # Comfy 를 직접(우리 --output-directory 없이) 켰으면 출력 폴더가 다르다 → Comfy 의 /view 로 받아 온다
            qs = urllib.parse.urlencode({"filename": outs[0]["filename"], "subfolder": outs[0].get("subfolder", ""), "type": outs[0].get("type", "output")})
            with urllib.request.urlopen(URL + "/view?" + qs, timeout=60) as r:
                dst.write_bytes(r.read())
        else:
            for i in range(10):               # Comfy 0.49 의 출력 폴더 스캐너가 방금 쓴 파일을 잠깐 잡고 있을 때가 있다
                try:
                    shutil.move(src, dst)
                    break
                except PermissionError:
                    if i == 9:
                        raise
                    time.sleep(1)
        write(dst.with_suffix(".json"), {"seed": seed, "positive": pos, "negative": neg, "settings": prj.data["settings"], **info,
                                         "lora": [prj.data["settings"].get("lora"), prj.people.get(c, {}).get("lora")], "sec": round(time.time() - t0, 1)})
        with LOCK:
            if not info.get("refgen") and not info.get("free"):
                prj.index.setdefault((c, n), []).append(name)
                if prj.flags.get(c, {}).pop(str(n), None) is not None:   # 새 후보가 들어오면 「다시」 표시는 풀린다
                    prj.save_flags()
            self.done_count += 1
            self.log.append({"t": time.strftime("%H:%M:%S"), "who": c, "code": n, "ok": True, "sec": round(time.time() - t0, 1), "file": name})
