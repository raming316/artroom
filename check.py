# -*- coding: utf-8 -*-
"""1차 점검 — WD 태거(SmilingWolf wd-eva02-large-tagger-v3, ONNX, CPU)로 후보 그림의 태그를 읽어
인물 외모(눈 색 · 머리색 · 머리 길이 · 오드아이) · 장면(눈 감음 · 사람 수)과 어긋나는 점을 「의심」으로 적는다.

잡는 것: 눈 색 다름 · heterochromia · 머리색/길이 다름 · 눈 감는 장면인데 눈 뜸 · 1인 장면에 2girls/multiple views · 남캐가 여자로.
못 잡는 것: 손가락 · 구도 뭉개짐 · 미묘한 얼굴 드리프트 · 체형. 결과는 「틀림」이 아니라 「의심」이다(갈색·주황·노랑처럼 경계가 흐린 색은 한 가족으로 묶어 오탐을 줄였다).
GPU 를 쓰지 않는다(Comfy 옆에 GPU 도구를 띄우지 않는다). 장당 CPU 2~5초.
"""
import csv
import os
import re
import threading
import time
from pathlib import Path

import numpy as np

from data import plain, tags, scene_hides_eyes

MODEL_DIR = Path("_unset")      # config.tagger_dir (model.onnx · selected_tags.csv)
_lock = threading.Lock()


def configure(cfg):
    global MODEL_DIR, _sess, _names
    MODEL_DIR = Path(cfg["tagger_dir"]) if cfg.get("tagger_dir") else Path("_unset")
    _sess = _names = None
_sess = None
_names = None
_size = 448

# 색 가족: 같은 가족이면 같은 색으로 본다
FAMILY = {}
for fam, cols in {"warm": ["brown", "orange", "yellow", "amber", "gold"], "blue": ["blue", "aqua", "light blue"],
                  "green": ["green", "teal", "jade"], "red": ["red", "pink"], "purple": ["purple", "violet"],
                  "grey": ["grey", "gray", "silver", "white"], "black": ["black"], "blonde": ["blonde", "platinum blonde"],
                  "lbrown": ["light brown", "dark blonde"]}.items():
    for c in cols:
        FAMILY[c] = fam
# 이웃 가족: 태거가 자주 헷갈리는 짝은 어긋남으로 치지 않는다 (전수 점검 교훈 —
# 연갈색 머리가 brown hair 로, 검은 눈이 brown eyes 로, 회색 눈이 blue eyes 로 읽히는 게 의심의 대부분이었다)
ADJACENT = {"lbrown": {"warm", "blonde"}, "blonde": {"lbrown"}, "warm": {"lbrown", "black"},
            "black": {"warm"}, "grey": {"blue"}, "blue": {"grey"}}


def _near(fam, wants):
    """fam 이 기대 가족이거나 그 이웃이면 True"""
    return fam in wants or any(fam in ADJACENT.get(w, ()) for w in wants)
EYE_COLORS = ["brown eyes", "orange eyes", "yellow eyes", "amber eyes", "blue eyes", "aqua eyes", "green eyes", "red eyes", "pink eyes",
              "purple eyes", "grey eyes", "silver eyes", "white eyes", "black eyes"]
HAIR_COLORS = ["brown hair", "orange hair", "blonde hair", "light brown hair", "platinum blonde hair", "blue hair", "aqua hair", "light blue hair",
               "green hair", "red hair", "pink hair", "purple hair", "grey hair", "silver hair", "white hair", "black hair"]
HAIR_LEN = ["very short hair", "short hair", "medium hair", "long hair", "very long hair", "absurdly long hair"]
LEN_RANK = {t: i for i, t in enumerate(HAIR_LEN)}


def ready():
    return (MODEL_DIR / "model.onnx").is_file() and (MODEL_DIR / "selected_tags.csv").is_file()


def _load():
    global _sess, _names, _size
    with _lock:
        if _sess is not None:
            return
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = max(2, (os.cpu_count() or 8) // 2)   # CPU 절반 (4스레드면 한 장 4.8초, 16스레드면 1.7초쯤)
        _sess = ort.InferenceSession(str(MODEL_DIR / "model.onnx"), so, providers=["CPUExecutionProvider"])
        shp = _sess.get_inputs()[0].shape
        _size = int(shp[1]) if isinstance(shp[1], int) else 448
        with open(MODEL_DIR / "selected_tags.csv", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        _names = [(r["name"].replace("_", " "), int(r["category"])) for r in rows]


def tag(path, thr=0.1):
    """그림 → {태그: 확신도} (일반 태그만, thr 이상)"""
    from PIL import Image
    _load()
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    im = Image.alpha_composite(bg, im).convert("RGB")
    w, h = im.size
    s = max(w, h)
    sq = Image.new("RGB", (s, s), (255, 255, 255))
    sq.paste(im, ((s - w) // 2, (s - h) // 2))
    sq = sq.resize((_size, _size), Image.BICUBIC)
    x = np.asarray(sq, dtype=np.float32)[:, :, ::-1]      # RGB → BGR (WD 태거 입력 규약)
    x = np.expand_dims(x, 0)
    probs = _sess.run(None, {_sess.get_inputs()[0].name: x})[0][0]
    out = {}
    for (name, cat), p in zip(_names, probs):
        if cat == 0 and p >= thr:
            out[name] = float(p)
    return out


def _colors(text, kind):
    """외모 말에서 눈/머리 색 태그 → 가족 집합"""
    fams = set()
    for t in tags(plain(text)):
        # 「dark green eyes」「deep blue hair」처럼 짙기 수식어가 붙은 색도 그 색 가족으로 (안 그러면 dark green eyes 인물이 black 만 기대돼 전부 오탐)
        dark = t.startswith(("dark ", "deep "))
        t = re.sub(r"^(dark|deep|pale|bright) (?!blonde|brown)", "", t)
        m = re.fullmatch(r"(light blue|light brown|dark blonde|platinum blonde|[a-z]+) " + kind, t)
        if m and m.group(1) in FAMILY:
            fams.add(FAMILY[m.group(1)])
            if dark and FAMILY[m.group(1)] == "red":    # 「dark red hair」는 태거가 brown hair 로 읽는다
                fams.add("warm")
    return fams


def _best(t, keys):
    best, bp = None, 0.0
    for k in keys:
        if t.get(k, 0) > bp:
            best, bp = k, t[k]
    return best, bp


def expect(prj, c, n):
    """이 인물 · 장면에서 기대하는 것"""
    p, s = prj.people[c], prj.scenes[n]
    looks = ", ".join(x for x in (p.get("looks", ""), p.get("tone", "")) if x)
    scene = s.get("per", {}).get(c, {}).get("scene", s.get("scene", ""))
    who = s.get("per", {}).get(c, {}).get("people", s.get("people", ""))
    sc = plain(scene).lower() + ", " + plain(who).lower()
    lp = plain(looks).lower()
    lens = [t for t in tags(lp) if t in LEN_RANK]
    return {"eye": _colors(looks, "eyes"), "hair": _colors(looks, "hair"), "len": lens[-1] if lens else "",
            "hetero": "heterochromia" in lp, "sex": p["sex"], "hides": scene_hides_eyes(prj, c, n),
            "boy": "1boy" in sc or "hetero" in sc, "back": any(k in sc for k in ("from behind", "facing away", "back of head")),
            "hat": any(k in lp for k in ("hood", "helmet", "veil"))}


KEEP = set(EYE_COLORS) | set(HAIR_COLORS) | set(HAIR_LEN) | {
    "closed eyes", "half-closed eyes", "heterochromia", "multiple views", "2girls", "multiple girls", "1boy", "1girl", "hetero", "multiple boys", "2boys"}


def inspect(prj, c, n, path):
    """후보 한 장 점검 → (의심 목록, 참고 태그)"""
    return judge(expect(prj, c, n), tag(path))


def rescore(prj, whos=None):
    """저장된 태그로 다시 판정한다(기준을 고친 뒤 태거를 다시 돌리지 않고). → (다시 판정한 수, 의심 수)"""
    n_all = found = 0
    for c, d in prj.checks.items():
        if whos and c not in whos:
            continue
        for k, ck in d.items():
            if not ck.get("tags") or any(i.startswith("점검 실패") for i in ck.get("issues", [])):
                continue
            issues, _ = judge(expect(prj, c, int(k)), dict(ck["tags"]))
            ck["issues"] = issues
            n_all += 1
            found += bool(issues)
    prj.save_checks()
    return n_all, found


def judge(e, t):
    """기대(expect) 와 태그(tag) → (의심 목록, 참고 태그)"""
    issues = []
    closed = t.get("closed eyes", 0)
    eye, ep = _best(t, EYE_COLORS)
    hair, hp = _best(t, HAIR_COLORS)
    # 눈: 감는 장면인데 떴으면 적고, 떠 있는 눈은(감는 장면이라도) 색을 본다
    # 반쯤 감은 눈(half-closed eyes)은 눈 뜸으로 치지 않는다 — 눈을 가늘게 뜬 표정이 자연스러운 장면이 많다
    if e["hides"] and closed < 0.3 and t.get("half-closed eyes", 0) < 0.5:
        issues.append(f"눈 뜸 (closed eyes {closed:.2f})")
    # 남자가 함께 나오는 장면은 태거가 상대 남자의 눈·머리도 읽으므로 눈은 더 확실할 때만, 머리색은 보지 않는다
    if not e["back"] and closed < 0.5 and eye and ep >= (0.7 if e["boy"] else 0.45) and e["eye"]:
        fam = FAMILY.get(eye.replace(" eyes", ""))
        want = max((t.get(k, 0) for k in EYE_COLORS if FAMILY.get(k.replace(" eyes", "")) in e["eye"]), default=0)
        if not _near(fam, e["eye"]) and want < 0.25:
            issues.append(f"눈 색 {eye} {ep:.2f} (기대 {'/'.join(sorted(e['eye']))})")
    if not e["hetero"] and t.get("heterochromia", 0) >= 0.4 and not e["hides"]:
        issues.append(f"오드아이 의심 {t['heterochromia']:.2f}")
    # 머리
    if hair and hp >= 0.5 and e["hair"] and not e["hat"] and not e["boy"]:
        fam = FAMILY.get(hair.replace(" hair", ""))
        want = max((t.get(k, 0) for k in HAIR_COLORS if FAMILY.get(k.replace(" hair", "")) in e["hair"]), default=0)
        if not _near(fam, e["hair"]) and want < 0.25:
            issues.append(f"머리색 {hair} {hp:.2f} (기대 {'/'.join(sorted(e['hair']))})")
    if e["len"]:
        got, gp = _best(t, HAIR_LEN)
        if got and gp >= 0.55 and abs(LEN_RANK[got] - LEN_RANK[e["len"]]) >= 2:
            issues.append(f"머리 길이 {got} {gp:.2f} (기대 {e['len']})")
    # 사람 수 · 성별
    if t.get("multiple views", 0) >= 0.4:
        issues.append(f"multiple views {t['multiple views']:.2f}")
    if e["sex"] == "f":
        if t.get("2girls", 0) >= 0.45 or t.get("multiple girls", 0) >= 0.55:
            issues.append(f"여자 둘 {max(t.get('2girls', 0), t.get('multiple girls', 0)):.2f}")
        if not e["boy"] and (t.get("1boy", 0) >= 0.6 or t.get("hetero", 0) >= 0.5):
            issues.append(f"남자 등장 {max(t.get('1boy', 0), t.get('hetero', 0)):.2f}")
    else:
        if t.get("1girl", 0) >= 0.6 and not e["boy"]:
            issues.append(f"여자로 나옴 (1girl {t['1girl']:.2f})")
        if t.get("multiple boys", 0) >= 0.5 or t.get("2boys", 0) >= 0.45:
            issues.append(f"남자 둘 {max(t.get('multiple boys', 0), t.get('2boys', 0)):.2f}")
    keep = {k: round(v, 2) for k, v in t.items() if k in KEEP}
    return issues, keep


def run(prj, whos, job=None, redo=False, pairs=None):
    """인물들의 대표 후보를 점검해 checks.json 에 적는다. job 이 있으면 진행을 알린다. pairs=[(c, n)…] 를 주면 그 번호만(항상 다시)"""
    if not ready():
        raise RuntimeError(f"점검 모델이 없어요 ({MODEL_DIR}\\model.onnx)")
    todo = []
    keys = sorted(pairs) if pairs is not None else sorted(k for k in prj.index if k[0] in set(whos))
    for (c, n) in keys:
        f = prj.target(c, n)
        if not f or n in prj.people[c].get("skip", []):
            continue
        if pairs is None and not redo and prj.check_of(c, n):
            continue
        todo.append((c, n, f))
    if job:
        job.total = len(todo)
    found = 0
    for i, (c, n, f) in enumerate(todo):
        if job and getattr(job, "stop", False):   # /api/job/stop — 여기까지 저장하고 멈춘다 (다음 실행은 안 본 번호만 이어서)
            prj.save_checks()
            job.msg = f"점검 {job.done}/{len(todo)}장에서 멈춤 · 의심 {found}"
            return job.done, found
        if job:
            job.msg = f"{prj.people[c]['name']} {n} · 의심 {found}"
        try:
            issues, keep = inspect(prj, c, n, prj.folder(c, n) / f)
        except Exception as e:  # noqa: BLE001
            issues, keep = [f"점검 실패: {str(e)[:80]}"], {}
        if issues:
            found += 1
        prj.checks.setdefault(c, {})[str(n)] = {"file": f, "issues": issues, "tags": keep, "t": time.strftime("%Y-%m-%d %H:%M")}
        if job:
            job.done = i + 1
        if i % 20 == 19:
            prj.save_checks()
    prj.save_checks()
    if job:
        job.msg = f"점검 {len(todo)}장 · 의심 {found}장"
    return len(todo), found
