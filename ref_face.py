# -*- coding: utf-8 -*-
r"""참고 그림(전신) 얼굴 다듬기 — 얼굴만 잘라 1024로 다시 그려 붙인다. 전신에선 눈이 작아 눈 색이 갈라질 때 쓴다.

python -I ref_face.py {작품} {인물} {refs\cands 파일 이름} [--denoise 0.45] [--eyes "grey eyes"]
결과: 같은 폴더에 {이름}f.png (+ .json). 그림공방 인물 창의 참고 후보에 바로 뜬다.
"""
import argparse
import json
import random
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")
import comfy  # noqa: E402
import config  # noqa: E402
import data  # noqa: E402
from data import drop, join, tags  # noqa: E402

config.apply()

ap = argparse.ArgumentParser()
ap.add_argument("pid")
ap.add_argument("code")
ap.add_argument("file")
ap.add_argument("--denoise", type=float, default=0.45)
ap.add_argument("--eyes", default="")        # 비우면 외모 태그의 눈 색을 그대로 쓴다
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()

data.load_all()
prj = data.PROJECTS[a.pid]
p, cfg = prj.people[a.code], prj.data["settings"]
src = prj.ref_dir(a.code) / "cands" / a.file
if not src.is_file():
    sys.exit(f"없음: {src}")
box = comfy.find_face(src)
if not box:
    sys.exit("얼굴을 찾지 못했어요")
x, y, s = box
ref_on = prj.ref_active(a.code)
style = drop(cfg["style"], set(tags(cfg.get("refDrop", "")))) if ref_on else cfg["style"]
eyes = a.eyes or ", ".join(t for t in tags(data.plain(p["looks"])) if "eyes" in t)
pos = join(cfg["quality"], "safe", "1boy, solo, male focus" if p["sex"] == "m" else "1girl, solo", cfg["trigger"] if cfg.get("lora") else "",
           "" if ref_on else p["looks"], f"1.5::{eyes}::, both eyes same color, symmetrical eyes" if eyes else "",   # 강조는 1.5::…:: 꼴(괄호는 conv 가 이스케이프)
           "face focus, close-up, portrait, detailed face, detailed eyes, neutral expression, closed mouth, looking at viewer, simple background, white background", style)
neg = join(cfg["negative"], p["negative"], "1.6::heterochromia, odd eyes, mismatched eyes, different colored eyes::", "nsfw, nude")
g, model, rinfo = comfy.base_graph(prj, a.code, -1, pos, neg, alt=True)      # 참고 얼굴은 품질 우선 → 보조(base) 모델
feather = max(8, s // 12)
seed = a.seed or random.randrange(1, 2**31)
prefix = f"artroom/{a.pid}_{a.code}_refface"
g.update({
    "20": {"class_type": "LoadImage", "inputs": {"image": comfy.to_input(src, f"refface_{a.pid}_{a.code}.png")}},
    "21": {"class_type": "ImageCrop", "inputs": {"image": ["20", 0], "width": s, "height": s, "x": x, "y": y}},
    "22": {"class_type": "ImageScale", "inputs": {"image": ["21", 0], "upscale_method": "lanczos", "width": 1024, "height": 1024, "crop": "disabled"}},
    "23": {"class_type": "VAEEncode", "inputs": {"pixels": ["22", 0], "vae": ["3", 0]}},
    "9": comfy.sampler(cfg, model, ["23", 0], seed, a.denoise, alt=True),
    "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}},
    "24": {"class_type": "ImageScale", "inputs": {"image": ["10", 0], "upscale_method": "lanczos", "width": s, "height": s, "crop": "disabled"}},
    "25": {"class_type": "SolidMask", "inputs": {"value": 1.0, "width": s, "height": s}},
    "26": {"class_type": "FeatherMask", "inputs": {"mask": ["25", 0], "left": feather, "top": feather, "right": feather, "bottom": feather}},
    "27": {"class_type": "ImageCompositeMasked", "inputs": {"destination": ["20", 0], "source": ["24", 0], "x": x, "y": y, "resize_source": False, "mask": ["26", 0]}},
    "11": {"class_type": "SaveImage", "inputs": {"images": ["27", 0], "filename_prefix": prefix}},
})
t0 = time.time()
pid = comfy.api("/prompt", {"prompt": g})["prompt_id"]
while True:
    h = comfy.api(f"/history/{pid}")
    if pid in h:
        break
    time.sleep(0.5)
st = h[pid]["status"]
if st["status_str"] != "success":
    sys.exit(json.dumps(st.get("messages"), ensure_ascii=False)[-400:])
o = [o for v in h[pid]["outputs"].values() for o in v.get("images", [])][0]
out = comfy.COMFY_OUT.parent / o.get("subfolder", "") / o["filename"]
dst = src.with_name(src.stem + "f.png")
shutil.move(out, dst)
data.write(dst.with_suffix(".json"), {"seed": seed, "positive": pos, "negative": neg, "face": a.file, "box": [x, y, s], "denoise": a.denoise, **rinfo, "sec": round(time.time() - t0, 1)})
print(f"됐어요: {dst.name} ({time.time() - t0:.1f}초, 얼굴 {s}px)")
