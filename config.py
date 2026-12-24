# -*- coding: utf-8 -*-
r"""그림공방 설정 — 이 PC 의 폴더 경로를 config.json 한 파일에 모은다.

config.json (이 파일과 같은 폴더):
  data_root      작품 자료 폴더            예: D:\artroom      → {작품}\project.json · candidates · censored · export …
  comfy_dir      ComfyUI 포터블 폴더       예: D:\ComfyUI_windows_portable  (안에 python_embeded\ 와 ComfyUI\ 가 있는 곳)
  models_dir     모델 폴더                  기본 {comfy_dir}\ComfyUI\models  (diffusion_models · text_encoders · vae · loras · censor · wd14)
  censor_models  검열 YOLO 모델 파일 2개     기본 {models_dir}\censor\nsfw-anime-xl-x1280.pt · ntd11_anime_nsfw_segm_v5-variant1.pt
  tagger_dir     WD 태거 폴더               기본 {models_dir}\wd14\wd-eva02-large-tagger-v3  (model.onnx · selected_tags.csv)
  backup_dir     백업 폴더                  기본 {data_root}\_backup
  port           서버 포트                  기본 8200
  allow_nets     접속을 허용할 주소 대역     기본 ["100.64.0.0/10"] (Tailscale). 집 와이파이에서 폰으로 보려면 "192.168.0.0/16" 같은 걸 더한다. 127.0.0.1 은 항상 허용
  lora           새 작품의 기본 그림체 LoRA  기본 "" (없음). 각자 LoRA 파일을 models\loras 에 넣고 설정에서 고른다

config.json 이 없거나 필수 경로가 비어 있으면 서버는 설정 화면(setup.html)을 띄운다.
"""
import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATH = HERE / "config.json"
CENSOR_FILES = ["nsfw-anime-xl-x1280.pt", "ntd11_anime_nsfw_segm_v5-variant1.pt"]
TAGGER_NAME = "wd-eva02-large-tagger-v3"
REQUIRED_MODELS = {                      # Comfy 모델 폴더 안에서 있어야 하는 파일 (설정 화면 「확인」이 본다)
    "diffusion_models": ["anima-turbo-v1.2b.safetensors", "anima-base-v1.0.safetensors"],
    "text_encoders": ["qwen_3_06b_base.safetensors"],
    "vae": ["qwen_image_vae.safetensors"],
    "loras": ["snapref_v3.safetensors"],
}
DEFAULT = {"data_root": "", "comfy_dir": "", "models_dir": "", "censor_models": [], "tagger_dir": "", "backup_dir": "",
           "port": 8200, "allow_nets": ["100.64.0.0/10"], "lora": ""}
CFG = {}


def read():
    try:
        return json.loads(PATH.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def fill(c):
    """비어 있는 선택 항목을 기본값으로 채운 사본"""
    c = {**DEFAULT, **{k: v for k, v in (c or {}).items() if v not in (None, "")}}
    if c["comfy_dir"] and not c["models_dir"]:
        c["models_dir"] = str(Path(c["comfy_dir"]) / "ComfyUI" / "models")
    if c["models_dir"]:
        if not c["censor_models"]:
            c["censor_models"] = [str(Path(c["models_dir"]) / "censor" / f) for f in CENSOR_FILES]
        if not c["tagger_dir"]:
            c["tagger_dir"] = str(Path(c["models_dir"]) / "wd14" / TAGGER_NAME)
    if c["data_root"] and not c["backup_dir"]:
        c["backup_dir"] = str(Path(c["data_root"]) / "_backup")
    try:
        c["port"] = int(c["port"])
    except (TypeError, ValueError):
        c["port"] = 8200
    return c


def ready(c=None):
    c = fill(c if c is not None else read())
    return bool(c["data_root"] and c["comfy_dir"]) and Path(c["data_root"]).is_dir() and (Path(c["comfy_dir"]) / "ComfyUI" / "main.py").is_file()


def check(c):
    """설정 화면 「확인」: 항목마다 {ok, msg}. 없는 모델은 이름을 적어 준다"""
    c = fill(c)
    out = {}
    d = Path(c["data_root"]) if c["data_root"] else None
    out["data_root"] = {"ok": bool(d and (d.is_dir() or d.parent.is_dir())),
                        "msg": "" if d and d.is_dir() else ("폴더가 없어요 (저장할 때 만들어요)" if d and d.parent.is_dir() else ("상위 폴더가 없어요 (드라이브 · 경로 확인)" if d else "경로를 적어 주세요"))}
    cd = Path(c["comfy_dir"]) if c["comfy_dir"] else None
    if not cd:
        out["comfy_dir"] = {"ok": False, "msg": "경로를 적어 주세요"}
    elif not (cd / "ComfyUI" / "main.py").is_file():
        out["comfy_dir"] = {"ok": False, "msg": "ComfyUI\\main.py 가 없어요 (포터블 압축을 푼 폴더, 안에 python_embeded 와 ComfyUI 가 있는 곳)"}
    elif not (cd / "python_embeded" / "python.exe").is_file():
        out["comfy_dir"] = {"ok": False, "msg": "python_embeded\\python.exe 가 없어요 (포터블 판이 아닌 것 같아요)"}
    else:
        node = cd / "ComfyUI" / "custom_nodes"
        has_snap = any(p.is_dir() and "snapref" in p.name.lower() for p in node.glob("*")) if node.is_dir() else False
        out["comfy_dir"] = {"ok": True, "msg": "" if has_snap else "SnapRef 커스텀 노드가 custom_nodes 에 없어요 (참고 그림 기능이 안 돼요)"}
    md = Path(c["models_dir"]) if c["models_dir"] else None
    miss = [f"{sub}\\{f}" for sub, fs in REQUIRED_MODELS.items() for f in fs if not (md and (md / sub / f).is_file())] if md else []
    out["models_dir"] = {"ok": bool(md and md.is_dir()) and not miss, "msg": (("없음: " + " · ".join(miss)) if miss else "") if md and md.is_dir() else "폴더가 없어요"}
    cm = [Path(x) for x in c["censor_models"]]
    missc = [p.name for p in cm if not p.is_file()]
    out["censor_models"] = {"ok": not missc, "msg": ("없음: " + " · ".join(missc)) if missc else ""}
    td = Path(c["tagger_dir"]) if c["tagger_dir"] else None
    ok_t = bool(td and (td / "model.onnx").is_file() and (td / "selected_tags.csv").is_file())
    out["tagger_dir"] = {"ok": ok_t, "msg": "" if ok_t else "model.onnx · selected_tags.csv 가 없어요 (1차 점검을 안 쓰면 비워 둬도 돼요)"}
    bd = Path(c["backup_dir"]) if c["backup_dir"] else None
    out["backup_dir"] = {"ok": bool(bd and (bd.is_dir() or bd.parent.is_dir())), "msg": "" if bd and bd.is_dir() else "폴더가 없어요 (첫 백업 때 만들어요)"}
    out["port"] = {"ok": 1024 <= c["port"] <= 65535, "msg": ""}
    bad = []
    import ipaddress
    for n in c["allow_nets"]:
        try:
            ipaddress.ip_network(n, strict=False)
        except ValueError:
            bad.append(n)
    out["allow_nets"] = {"ok": not bad, "msg": ("잘못된 대역: " + ", ".join(bad)) if bad else ""}
    out["ready"] = all(out[k]["ok"] for k in ("data_root", "comfy_dir", "port", "allow_nets"))
    return out


def save(c):
    c = fill(c)
    Path(c["data_root"]).mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, PATH)
    return c


def extra_model_paths(c):
    """모델 폴더가 Comfy 자기 폴더(ComfyUI\\models)가 아니면 extra_model_paths.yaml 에 알려 준다 (한 번만)"""
    cd, md = Path(c["comfy_dir"]), Path(c["models_dir"])
    if not cd.is_dir() or not md.is_dir() or md.resolve() == (cd / "ComfyUI" / "models").resolve():
        return
    y = cd / "ComfyUI" / "extra_model_paths.yaml"
    old = y.read_text(encoding="utf-8") if y.is_file() else ""
    if "artroom:" in old or md.resolve().as_posix().lower() in old.replace("\\", "/").lower():   # 이미 그 폴더를 알고 있으면 손대지 않는다
        return
    base = md.as_posix()
    y.write_text(old.rstrip() + ("\n\n" if old.strip() else "") + f"artroom:\n  base_path: {base}\n  diffusion_models: diffusion_models\n  text_encoders: text_encoders\n  vae: vae\n  loras: loras\n", encoding="utf-8")


def copy_sample(c):
    """예시 작품(sample)을 자료 폴더에 넣는다 (이미 있으면 그대로)"""
    src, dst = HERE / "예시_작품" / "sample", Path(c["data_root"]) / "sample"
    if src.is_dir() and not (dst / "project.json").exists():
        shutil.copytree(src, dst, dirs_exist_ok=True)
        return True
    return False


def apply(c=None):
    """모듈들의 경로 전역을 이 설정으로 맞춘다. 서버가 켜질 때와 설정을 저장했을 때 부른다"""
    global CFG
    CFG = fill(c if c is not None else read())
    import backup, censor, check, comfy, data  # noqa: E401
    data.configure(CFG)
    comfy.configure(CFG)
    censor.configure(CFG)
    check.configure(CFG)
    backup.configure(CFG)
    if ready(CFG):
        extra_model_paths(CFG)
    return CFG
