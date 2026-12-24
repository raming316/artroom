# -*- coding: utf-8 -*-
r"""모델 받기 — 그림공방이 쓰는 모델 파일을 공식 배포처에서 받아 모델 폴더에 넣는다.

python -I 모델_받기.py {모델 폴더} [--only 이름,이름] [--skip 이름,이름] [--list]
  모델 폴더: 보통 {ComfyUI 포터블}\ComfyUI\models  (comfy_설치.bat 가 자동으로 넘긴다)

받는 것(전부 공식 배포처 · 로그인 없이 받을 수 있는 것만):
  anima-turbo   diffusion_models\anima-turbo-v1.2b.safetensors   CircleStone Labs Non-Commercial License v1.2 (비상업)
  anima-base    diffusion_models\anima-base-v1.0.safetensors     위와 같음 (얼굴 다듬기 · 전신 참고 · 보조 모델)
  qwen-te       text_encoders\qwen_3_06b_base.safetensors        Qwen3-0.6B-Base 리패키징 · Apache-2.0
  qwen-vae      vae\qwen_image_vae.safetensors                   Qwen-Image VAE · Apache-2.0
  snapref       loras\snapref_v3.safetensors                     SnapRef v3 (Anima 참고 어댑터) · CircleStone NC v1.2
  wd-tagger     wd14\wd-eva02-large-tagger-v3\model.onnx · selected_tags.csv   SmilingWolf · Apache-2.0 (1차 점검)
  censor-xl     censor\nsfw-anime-xl-x1280.pt                    01miku anime-nsfw-segm-yolo26 · MIT (Ultralytics 가중치는 AGPL-3.0 해석도 있음)
받지 않는 것: censor\ntd11_anime_nsfw_segm_v5-variant1.pt — Civitai 로그인이 필요하고 재배포 조건이 명시돼 있지 않다.
  → https://civitai.com/models/1313556 에서 v5.0-variant1 zip 을 받아 풀고 .pt 를 censor\ 에 넣으세요 (선택. 없어도 검열은 censor-xl 하나로 된다).
받다 끊기면 다시 돌리면 이어받는다(.part 파일). 다 받은 파일은 크기를 보고 건너뛴다.
"""
import argparse
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
HF = "https://huggingface.co"
FILES = [
    # (이름, 모델 폴더 안 경로, URL, 예상 크기 바이트(0 = 모름), 라이선스)
    ("anima-turbo", "diffusion_models/anima-turbo-v1.2b.safetensors",
     f"{HF}/circlestone-labs/Anima/resolve/main/split_files/diffusion_models/anima-turbo-v1.2b.safetensors", 4182230656, "CircleStone NC v1.2"),
    ("anima-base", "diffusion_models/anima-base-v1.0.safetensors",
     f"{HF}/circlestone-labs/Anima/resolve/main/split_files/diffusion_models/anima-base-v1.0.safetensors", 4182218328, "CircleStone NC v1.2"),
    ("qwen-te", "text_encoders/qwen_3_06b_base.safetensors",
     f"{HF}/circlestone-labs/Anima/resolve/main/split_files/text_encoders/qwen_3_06b_base.safetensors", 1192135096, "Apache-2.0 (Qwen3)"),
    ("qwen-vae", "vae/qwen_image_vae.safetensors",
     f"{HF}/Comfy-Org/Qwen-Image_ComfyUI/resolve/main/split_files/vae/qwen_image_vae.safetensors", 253806246, "Apache-2.0"),
    ("snapref", "loras/snapref_v3.safetensors",
     f"{HF}/0ppxnhximxr/snapref-v3/resolve/main/snapref_v3.safetensors", 763737160, "CircleStone NC v1.2"),
    ("wd-tagger", "wd14/wd-eva02-large-tagger-v3/model.onnx",
     f"{HF}/SmilingWolf/wd-eva02-large-tagger-v3/resolve/main/model.onnx", 1260435999, "Apache-2.0"),
    ("wd-tagger", "wd14/wd-eva02-large-tagger-v3/selected_tags.csv",
     f"{HF}/SmilingWolf/wd-eva02-large-tagger-v3/resolve/main/selected_tags.csv", 308468, "Apache-2.0"),
    ("censor-xl", "censor/nsfw-anime-xl-x1280.pt",
     f"{HF}/01miku/anime-nsfw-segm-yolo26/resolve/main/nsfw-anime-xl-x1280.pt", 141836677, "MIT (01miku)"),
]
MANUAL = [("censor/ntd11_anime_nsfw_segm_v5-variant1.pt", "https://civitai.com/models/1313556  (v5.0-variant1 zip → 풀어서 .pt 만)  · 선택 · Civitai 로그인 필요")]
UA = {"User-Agent": "artroom-model-fetch/1.0"}


def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.1f} {u}" if u != "B" else f"{n} B"
        n /= 1024


def fetch(url, dst, size):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file() and (size == 0 or dst.stat().st_size == size):
        print(f"  있음: {dst.name} ({human(dst.stat().st_size)})")
        return True
    part = dst.with_suffix(dst.suffix + ".part")
    have = part.stat().st_size if part.is_file() else 0
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers={**UA, **({"Range": f"bytes={have}-"} if have else {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                if have and r.status != 206:        # 이어받기를 안 받아 주면 처음부터
                    have = 0
                total = have + int(r.headers.get("Content-Length") or 0)
                mode = "ab" if have else "wb"
                t0, last = time.time(), 0
                with open(part, mode) as f:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        if time.time() - last > 2:
                            last = time.time()
                            pct = f"{100 * have / total:5.1f}%" if total else ""
                            spd = have / max(0.1, time.time() - t0) / (1 << 20)
                            print(f"\r  {dst.name}: {pct} {human(have)}/{human(total)}  {spd:.1f} MB/s   ", end="", flush=True)
            print()
            if size and have != size:
                print(f"  크기가 달라요: {have} (예상 {size}) — 파일이 바뀌었거나 덜 받았어요. 다시 돌려 보세요.")
                return False
            part.replace(dst)
            return True
        except Exception as e:  # noqa: BLE001
            print(f"\n  받다 끊김({e}) — {attempt + 1}/5 다시 시도")
            time.sleep(3)
            have = part.stat().st_size if part.is_file() else 0
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("models_dir")
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    skip = {x.strip() for x in a.skip.split(",") if x.strip()}
    root = Path(a.models_dir)
    if a.list:
        for name, rel, url, size, lic in FILES:
            print(f"{name:12} {rel:55} {human(size):>9}  {lic}")
        return 0
    print(f"모델 폴더: {root}")
    print("※ Anima · SnapRef 가중치는 CircleStone Labs 비상업 라이선스예요(모델을 유료 서비스에 넣는 건 금지, 생성한 그림의 이용은 자유). 받으면 동의한 것으로 봐요.")
    ok = True
    for name, rel, url, size, lic in FILES:
        if (only and name not in only) or name in skip:
            continue
        print(f"[{name}] {rel}  ({human(size)} · {lic})")
        ok &= fetch(url, root / rel, size)
    print()
    for rel, how in MANUAL:
        f = root / rel
        print(f"직접 받기: {rel} — {'있음' if f.is_file() else '없음'} → {how}")
    print("\n" + ("다 받았어요." if ok else "일부를 못 받았어요. 위 메시지를 보고 다시 돌려 주세요."))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
