# -*- coding: utf-8 -*-
r"""[선택 기능] 인물 LoRA 학습 — 그림공방에서 고른 그 사람의 옷 입은 그림으로, 그림체 LoRA 위에 얹어서 학습한다.
보통은 참고 그림(SnapRef)으로 충분하다. 참고로 안 잡히는 주역에게만, 그리고 sd-scripts(Anima 지원판)를 따로 설치한 뒤에 쓴다 — README.md 참고.

python -I train_person.py {작품} {인물코드} [--steps 800] [--dry]
  자료: 자료 폴더의 그 작품에서 고른 옷 입은 장면(성인 장면 제외). 10장 이상 권장.
결과: {models_dir}\loras\p_{작품}_{인물}.safetensors · 발동어 {작품}_{인물}
작업 폴더: {data_root}\_train\person\{작품}_{인물}\ (full · head · person.toml · log.txt)
학습 환경(train_config.json, 이 폴더):
  {"sd_scripts_dir": "D:\\sd-scripts", "train_python": "D:\\sd-scripts\\venv\\Scripts\\python.exe"}
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding="utf-8")
import config  # noqa: E402
import data  # noqa: E402

CFG = config.apply()
TCFG = data.read(HERE / "train_config.json", {})
SD = Path(TCFG.get("sd_scripts_dir", ""))
TPY = Path(TCFG.get("train_python", ""))
MODELS = Path(CFG["models_dir"])
LORAS = MODELS / "loras"
TRAIN = Path(CFG["data_root"]) / "_train"
STYLE_WORDS = {"masterpiece", "best quality", "score_7", "safe", "detailed iris", "gradient eyes", "sparkling eyes", "detailed hair", "hair strands"}

ap = argparse.ArgumentParser()
ap.add_argument("pid")
ap.add_argument("code")
ap.add_argument("--steps", type=int, default=800)
ap.add_argument("--source", default="picks")     # 호환용 (picks 만 지원)
ap.add_argument("--dry", action="store_true")
a = ap.parse_args()

if not a.dry and not ((SD / "anima_train_network.py").is_file() and TPY.is_file()):
    sys.exit("train_config.json 의 sd_scripts_dir(anima_train_network.py 가 있는 곳) · train_python 을 먼저 맞추세요 (README.md)")

data.load_all()
prj = data.PROJECTS[a.pid]
p = prj.people[a.code]
trig = f"{a.pid}_{a.code}"
cfg = prj.data["settings"]
root = TRAIN / "person" / trig
full, head = root / "full" / "1_full", root / "head" / "1_head"
for d in (full, head):
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)


def plain(s):
    """학습 설명문은 강조 없이 맨 태그만: 1.3::x:: · (x:1.3) · \\( \\) 모두 벗긴다"""
    s = re.sub(r"\d+(?:\.\d+)?::(.*?)::", r"\1", s or "")
    s = re.sub(r"\(([^()]*?):\d+(?:\.\d+)?\)", r"\1", s)
    return s.replace("\\(", "(").replace("\\)", ")")


def strip_style(pos):
    return ", ".join(t for t in data.tags(plain(pos)) if t.lower() not in STYLE_WORDS and not t.startswith("(@") and not t.startswith("@"))


items = []  # (png 경로, 설명문)
for n in prj.scenes:
    if prj.needs_censor(n):
        continue
    src = prj.picked_path(a.code, n)
    if src and src.is_file():
        meta = data.read(src.with_suffix(".json"), {})
        cap = strip_style(meta.get("positive") or data.build(prj, a.code, n)[0])
        items.append((src, cap))
if not items:
    print("학습할 그림이 없어요 (고른 옷 입은 장면이 0장)")
    sys.exit(2)

# 얼굴 찾기(검열 모델 1 의 face 클래스) → 머리 자르기
det = None
try:
    from ultralytics import YOLO
    det = YOLO(str(CFG["censor_models"][0]))
except Exception as e:  # noqa: BLE001
    print("얼굴 찾기 없음:", e)

for i, (src, cap) in enumerate(items):
    name = f"{i:03d}"
    im = Image.open(src).convert("RGB")
    im.save(full / f"{name}.png")
    (full / f"{name}.txt").write_text(", ".join(x for x in (trig, cfg.get("trigger", "") if cfg.get("lora") else "", cap) if x), encoding="utf-8")
    box = None
    if det:
        r = det.predict(str(src), conf=0.3, imgsz=1024, device="cpu", verbose=False)[0]
        faces = [(float(b.conf), b.xyxy[0].tolist()) for b in r.boxes if r.names[int(b.cls)] in ("female face", "male face")]
        if faces:
            _, (x1, y1, x2, y2) = max(faces)
            cx, cy, s = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) * 1.9
            box = (cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2)
    if box:
        W, H = im.size
        x1, y1, x2, y2 = [int(max(0, min(v, W if k % 2 == 0 else H))) for k, v in enumerate(box)]
        im.crop((x1, y1, x2, y2)).resize((768, 768), Image.LANCZOS).save(head / f"{name}.png")
        looks = ", ".join(t for t in data.tags(cap) if not re.search(r"background|body|shot|standing|sitting|indoors|outdoors", t))
        (head / f"{name}.txt").write_text(", ".join(x for x in (trig, cfg.get("trigger", "") if cfg.get("lora") else "", "face focus, close-up", looks) if x), encoding="utf-8")

n_full, n_head = len(list(full.glob("*.png"))), len(list(head.glob("*.png")))
rep = max(1, min(6, round(60 / max(1, n_full))))
toml = root / "person.toml"
toml.write_text(f"""[general]
caption_extension = ".txt"
shuffle_caption = false

[[datasets]]
resolution = 1024
batch_size = 1
enable_bucket = false
  [[datasets.subsets]]
  image_dir = "{full.as_posix()}"
  num_repeats = {rep}
""" + (f"""
[[datasets]]
resolution = 512
batch_size = 1
enable_bucket = false
  [[datasets.subsets]]
  image_dir = "{head.as_posix()}"
  num_repeats = {rep}
""" if n_head else ""), encoding="utf-8")
print(f"자료: 전신 {n_full}장 · 얼굴 {n_head}장 · 반복 {rep} · 단계 {a.steps} · 발동어 {trig}", flush=True)
if a.dry:
    sys.exit(0)

args = [str(TPY), "anima_train_network.py",
        f"--pretrained_model_name_or_path={(MODELS / 'diffusion_models' / cfg.get('altModel', 'anima-base-v1.0.safetensors')).as_posix()}",
        f"--qwen3={(MODELS / 'text_encoders' / 'qwen_3_06b_base.safetensors').as_posix()}", f"--vae={(MODELS / 'vae' / 'qwen_image_vae.safetensors').as_posix()}",
        f"--dataset_config={toml.as_posix()}", f"--output_dir={LORAS.as_posix()}", f"--output_name=p_{trig}", "--save_model_as=safetensors",
        "--network_module=networks.lora_anima", "--network_dim=16", "--network_alpha=8", "--network_train_unet_only",
        "--learning_rate=1e-4", "--optimizer_type=AdamW8bit", "--lr_scheduler=constant_with_warmup", "--lr_warmup_steps=50",
        "--timestep_sampling=sigmoid", "--discrete_flow_shift=1.0", f"--max_train_steps={a.steps}",
        "--mixed_precision=bf16", "--save_precision=bf16", "--gradient_checkpointing", "--sdpa",
        "--cache_latents", "--cache_latents_to_disk", "--cache_text_encoder_outputs", "--cache_text_encoder_outputs_to_disk",
        "--vae_chunk_size=64", "--vae_disable_cache", "--max_data_loader_n_workers=2", "--persistent_data_loader_workers", "--seed=42"]
if cfg.get("lora"):
    args += [f"--base_weights={(LORAS / cfg['lora']).as_posix()}", f"--base_weights_multiplier={float(cfg.get('loraW', 1.0))}"]
env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
with open(root / "log.txt", "w", encoding="utf-8") as log:
    rc = subprocess.call(args, cwd=str(SD), stdout=log, stderr=subprocess.STDOUT, env=env)
print("끝 코드", rc, flush=True)
if rc == 0 and (LORAS / f"p_{trig}.safetensors").exists():
    print(json.dumps({"lora": f"p_{trig}.safetensors", "ltrig": trig}, ensure_ascii=False), flush=True)
sys.exit(rc)
