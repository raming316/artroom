# -*- coding: utf-8 -*-
"""그림공방 자료 — 작품(project.json) · 후보 그림 · 고르기.

자료 폴더: {config.data_root}\{작품}\
  project.json                 인물 · 장면(번호) · 설정
  candidates\{인물}\{번호}\*.png   후보 그림 (옆에 .json 으로 프롬프트)
  picks.json                   고른 그림 {인물: {번호: 파일 이름}}
  flags.json                   「다시」 표시 {인물: {번호: 이유}}  — 새 후보가 들어오면 풀린다
  checks.json                  1차 점검 결과 {인물: {번호: {"file": 점검한 후보, "issues": [...], "t": 시각}}}
"""
import json
import os
import re
import threading
from pathlib import Path

ROOT = Path("_unset")          # config.apply() 가 config.json 의 data_root 로 바꾼다
LOCK = threading.RLock()
DEFAULTS = {
    # 그림체 LoRA 는 기본 없음. 각자 LoRA 파일을 models\loras 에 넣고 설정에서 고른다(발동어도 함께). config.json 의 lora 가 새 작품의 기본값이 된다.
    "lora": "", "loraW": 1.0, "trigger": "",
    "quality": "masterpiece, best quality, score_7",
    "style": "detailed iris, gradient eyes, sparkling eyes, detailed hair, hair strands",
    # 부정 프롬프트 기본값은 품질·연대·해부 축 한 층만: early · old 는 Anima 연대 태그(옛 그림체에서 멀어지기), score_1~3 은 등급 태그.
    # 그림체 LoRA 와 짝인 부정(예: 턱선 태그)은 각자 설정에 더한다.
    # 부정은 CFG 1 인 Turbo 경로엔 작동하지 않고 base(얼굴 다듬기 · 참고 만들기, CFG 4.5)에서만 먹는다.
    "negative": ("worst quality, low quality, early, old, score_1, score_2, score_3, blurry, jpeg artifacts, chromatic aberration, "
                 "text, watermark, signature, artist name, bad hands, extra digits, missing fingers, bad anatomy"),
    # 기본 모델 = Anima Turbo(증류판): 10단계 · CFG 1 · 장당 7초(RTX 4070 급). 같은 시드에서 base 30단계(28초)와 얼굴·옷·그림체가 같고 눈은 더 안정(69장 비교).
    # 보조 모델 = base: 변주 폭이 필요할 때(「한 장 더」에서 「보조 모델로」) · 얼굴 다듬기 · 전신 참고 만들기 · 자유 뽑기의 「보조 모델」 · altFor 태그가 든 장면에 자동.
    "model": "anima-turbo-v1.2b.safetensors", "steps": 10, "cfg": 1.0,
    "altModel": "anima-base-v1.0.safetensors", "altSteps": 30, "altCfg": 4.5,
    # 이 태그가 장면에 있으면 보조(base) 모델로. 기본은 비움(전부 Turbo 로).
    # 한때 "closed eyes, sleeping" 이었음 — Turbo 가 감은 눈을 못 그리는 줄 알았으나, 실은 눈 태그가 같이 들어가서였다(build() 가 이제 그 장면에서 눈 태그를 뺀다).
    "altFor": "",
    "size": 1024, "sampler": "euler_ancestral", "scheduler": "simple",   # 1024: LoRA+참고면 눈이 살고 base 30초/장 (1280은 51초)
    # 참고 그림(SnapRef): 인물마다 refs/{code}/base.png 가 있으면 그 사람의 얼굴·옷을 거기서 읽는다
    "refAdapter": "snapref_v3.safetensors", "refMode": "char", "refW": 0.7, "refFidelity": 1.0,
    "refDrop": "sparkling eyes",            # 참고가 켜지면 그림체 말에서 빼는 태그 (참고와 겹쳐 별이 커진다)
    "refSize": [1024, 1536],                # 전신 참고 그림 크기
}


def configure(cfg):
    """config.apply() 가 부른다: 자료 폴더와 새 작품의 기본 LoRA"""
    global ROOT
    ROOT = Path(cfg["data_root"]) if cfg.get("data_root") else Path("_unset")
    DEFAULTS["lora"] = cfg.get("lora") or ""


def read(p, default=None):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def write(p, data):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


class Project:
    def __init__(self, pid):
        self.id, self.dir = pid, ROOT / pid
        self.data = read(self.dir / "project.json")
        self.data["settings"] = {**DEFAULTS, **self.data.get("settings", {})}
        self.picks = read(self.dir / "picks.json", {})
        self.flags = read(self.dir / "flags.json", {})
        self.checks = read(self.dir / "checks.json", {})
        self.rescan()

    @property
    def people(self):
        return {x["code"]: x for x in self.data["people"]}

    @property
    def scenes(self):
        return {x["code"]: x for x in self.data["scenes"]}

    def rescan(self):
        self.index = {}
        for d in self.dir.glob("candidates/*/*"):
            if d.name.isdigit():
                fs = sorted(f.name for f in d.glob("*.png"))
                if fs:
                    self.index[(d.parent.name, int(d.name))] = fs
        self.rescan_done()

    def rescan_done(self):
        """검열 · 내보내기 완료 여부 (파일 이름만 본다)"""
        self.cen = {}
        for f in self.dir.glob("censored/*/*.json"):
            if f.stem.isdigit():
                m = read(f, {})
                self.cen[(f.parent.name, int(f.stem))] = m
        # 내보냄 표시: 성인 장면은 검열본이 내보낸 뒤에 다시 저장됐으면(더 새 파일) 내보냄으로 치지 않는다 → 「내보내기」를 다시 눌러야 함
        self.exp = set()
        for f in self.dir.glob("export/*/*.webp"):
            if not f.stem.isdigit():
                continue
            cw = self.dir / "censored" / f.parent.name / f.name
            if cw.exists() and cw.stat().st_mtime > f.stat().st_mtime + 1:
                continue
            self.exp.add((f.parent.name, int(f.stem)))

    def needs_censor(self, n):
        return bool(self.scenes[n].get("nude"))

    def cen_state(self, c, n):
        """검열 상태: '' 없음 · 'auto' 자동만 됨(확인 필요) · 'ok' 확인됨 · 'stale' 고른 그림이 바뀜"""
        if not self.needs_censor(n):
            return ""
        m = self.cen.get((c, n))
        if not m:
            return ""
        if m.get("pick") != self.picks.get(c, {}).get(str(n), ""):
            return "stale"
        return "ok" if m.get("checked") else "auto"

    def save(self):
        write(self.dir / "project.json", self.data)

    def save_picks(self):
        write(self.dir / "picks.json", self.picks)

    # ── 「다시」 표시 · 1차 점검 ──
    def save_flags(self):
        write(self.dir / "flags.json", self.flags)

    def save_checks(self):
        write(self.dir / "checks.json", self.checks)

    def flag(self, c, n, on=True, why=""):
        with LOCK:
            if on:
                self.flags.setdefault(c, {})[str(n)] = why or "직접 표시"
            else:
                self.flags.get(c, {}).pop(str(n), None)
            self.save_flags()

    def flagged(self, c=None):
        """표시된 (인물, 번호) 목록"""
        return [(cc, int(n)) for cc, row in self.flags.items() if c is None or cc == c for n in row]

    def target(self, c, n):
        """지금 이 번호를 대표하는 후보: 고른 것, 없으면 가장 최근 것"""
        return self.picks.get(c, {}).get(str(n)) or (self.index.get((c, n)) or [""])[-1]

    def check_of(self, c, n):
        """대표 후보에 대한 점검 결과 (후보가 바뀌었으면 None = 아직 안 봄)"""
        ck = self.checks.get(c, {}).get(str(n))
        f = self.target(c, n)
        return ck if ck and f and ck.get("file") == f else None

    def folder(self, c, n):
        return self.dir / "candidates" / c / str(n)

    def fits(self, p, s):
        """이 인물에게 이 장면이 해당되는가 (성별만 본다. 건너뛰기는 따로)"""
        if s["target"] == "female":
            return p["sex"] == "f"
        if s["target"] == "male":
            return p["sex"] == "m"
        return True

    def todo(self, c, n):
        p, s = self.people[c], self.scenes[n]
        return self.fits(p, s) and n not in p.get("skip", []) and (c, n) not in self.index

    def status(self):
        out = {}
        for c, p in self.people.items():
            row = {}
            for n, s in self.scenes.items():
                if not self.fits(p, s):
                    continue
                fs = self.index.get((c, n), [])
                ck = self.check_of(c, n)
                row[str(n)] = {"n": len(fs), "pick": self.picks.get(c, {}).get(str(n), ""), "tgt": (self.picks.get(c, {}).get(str(n)) or (fs or [""])[-1]),
                               "skip": n in p.get("skip", []),
                               "cen": self.cen_state(c, n), "exp": (c, n) in self.exp, "adult": self.needs_censor(n),
                               "flag": self.flags.get(c, {}).get(str(n), ""), "chk": (ck or {}).get("issues") if ck else None}
            out[c] = row
        return out

    def picked_path(self, c, n):
        f = self.picks.get(c, {}).get(str(n), "")
        return self.folder(c, n) / f if f else None

    # ── 참고 그림 ──
    def ref_dir(self, c):
        return self.dir / "refs" / c

    def ref_path(self, c):
        """쓰고 있는 참고 그림 (없으면 None)"""
        f = self.ref_dir(c) / "base.png"
        return f if f.is_file() else None

    def ref_active(self, c):
        p = self.people[c]
        return bool(self.ref_path(c)) and p.get("refOn", True)

    def ref_info(self, c):
        f = self.ref_path(c)
        cands = sorted((x.name for x in (self.ref_dir(c) / "cands").glob("*.png")), reverse=True) if (self.ref_dir(c) / "cands").is_dir() else []
        p = self.people[c]
        return {"has": bool(f), "t": int(f.stat().st_mtime) if f else 0, "on": p.get("refOn", True), "w": p.get("refW", self.data["settings"]["refW"]),
                "src": p.get("refSrc", ""), "cands": cands}

    def set_ref(self, c, src, kind):
        """src 파일을 이 사람의 참고 그림으로. 이전 것은 base_prev.png 로 한 장 남긴다"""
        import shutil
        d = self.ref_dir(c)
        d.mkdir(parents=True, exist_ok=True)
        dst = d / "base.png"
        if dst.exists():
            shutil.copy2(dst, d / "base_prev.png")
        shutil.copy2(src, dst)
        p = self.people[c]
        p["refSrc"] = kind
        # 다른 그림체(올린 파일)를 참고로 쓰면 설정 세기 그대로, 이 도구로 뽑은 그림이면 0.6배 (로그 눈금이라 +0.7 ≈ 2배)
        p["refW"] = self.data["settings"]["refW"] if kind == "upload" else round(self.data["settings"]["refW"] * 0.6, 2)
        p.setdefault("refOn", True)
        self.save()
        return dst


PROJECTS = {}

# 작품별 핀셋 부정 태그 — 원본 작품의 시대·복식 억제용 태그는 새 작품으로 설정을 복사할 때 뺀다(현대물엔 modern·zipper 가 방해).
NEG_WORK = "modern, zipper, sneakers, embroidery, gold trim, ornate, filigree, excessive decoration, extra jewelry"

# 새 작품의 인물 기본 부정
NEG_BASE = ("multiple views, text, watermark, 1.5::reference sheet, character sheet, expressions::, 2::loli, child::, 1.5::aged down::, chibi, "
            "1.4::realistic, photorealistic, 3d::, 1.3::cropped head::, head out of frame, close-up, colored eyelashes, red eyeliner, yellow eyeliner, "
            "two-tone hair, colored inner hair, gradient hair, dark skin, tan, heterochromia")
NEG_F = NEG_BASE + ", female child, petite"
NEG_M = NEG_BASE + ", male child, 1.5::pussy::, vagina, breasts, 1.3::feminine::, androgynous, lipstick, 1girl, long eyelashes, thick eyelashes, eyeshadow"


def parse_people(text):
    """한 줄에 한 사람: 코드 | 이름 | f/m | 팀 | 외모 | 옷 | 부정(선택). '#'으로 시작하는 줄은 설명"""
    out, seen = [], set()
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        cols = [c.strip() for c in ln.split("|")]
        if len(cols) < 6:
            raise ValueError(f"칸이 모자라요 (코드 | 이름 | f/m | 팀 | 외모 | 옷): {ln[:60]}")
        code, name, sex, team, looks, outfit = cols[:6]
        neg = cols[6] if len(cols) > 6 and cols[6] else ""
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,23}", code):
            raise ValueError(f"코드는 영문 소문자·숫자·_ 2~24자: {code}")
        if code in seen:
            raise ValueError(f"코드가 겹쳐요: {code}")
        seen.add(code)
        sex = "m" if sex.lower().startswith(("m", "남")) else "f"
        base = NEG_M if sex == "m" else NEG_F
        out.append({"code": code, "name": name, "sex": sex, "team": team, "looks": looks, "outfit": outfit, "tone": "",
                    "negative": (base + ", " + neg) if neg else base, "skip": [], "lora": "", "loraW": 0.8, "ltrig": "", "refOn": True})
    if not out:
        raise ValueError("인물이 한 명도 없어요")
    return out


def new_project(pid, name, people, scenes_from="", settings_from=None):
    """새 작품 폴더 + project.json. 장면은 기존 작품에서 복사(인물별 per 는 비움), 설정도 복사.
    복사할 원본이 없으면(첫 작품) 예시 작품의 장면표를 쓴다"""
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,23}", pid):
        raise ValueError("작품 코드는 영문 소문자·숫자·_ 2~24자")
    if (ROOT / pid / "project.json").exists():
        raise ValueError(f"이미 있는 작품이에요: {pid}")
    src = PROJECTS.get(scenes_from) or PROJECTS.get(settings_from or "")
    if src:
        src_scenes, src_settings = src.data["scenes"], src.data["settings"]
    else:
        sample = read(Path(__file__).resolve().parent / "예시_작품" / "sample" / "project.json", {})
        src_scenes, src_settings = sample.get("scenes", []), {**DEFAULTS, **sample.get("settings", {})}
    scenes = []
    for s in src_scenes:
        s = dict(s)
        s["per"] = {}
        scenes.append(s)
    settings = dict((PROJECTS.get(settings_from or scenes_from) or src).data["settings"]) if (src or settings_from) else dict(src_settings)
    settings.pop("backupDir", None)
    if not settings.get("lora"):
        settings["lora"], settings["loraW"] = DEFAULTS["lora"], DEFAULTS["loraW"]   # 원본에 LoRA 가 없으면 config.json 의 기본 LoRA
    settings["negative"] = drop(settings.get("negative", DEFAULTS["negative"]), set(tags(NEG_WORK)))   # 원본 작품의 핀셋 태그는 새 작품에 안 가져간다
    write(ROOT / pid / "project.json", {"id": pid, "name": name, "people": people, "scenes": scenes, "settings": settings})
    write(ROOT / pid / "picks.json", {})
    PROJECTS[pid] = Project(pid)
    return PROJECTS[pid]


def load_all():
    PROJECTS.clear()
    if ROOT.name == "_unset":
        return PROJECTS
    ROOT.mkdir(parents=True, exist_ok=True)
    for f in sorted(ROOT.glob("*/project.json")):
        if f.parent.name.startswith("_"):
            continue
        try:
            PROJECTS[f.parent.name] = Project(f.parent.name)
        except Exception as e:  # noqa: BLE001  한 작품이 깨져도 나머지는 연다
            print(f"작품 {f.parent.name} 을 못 열었어요: {e}", flush=True)
    return PROJECTS


# ── 프롬프트 ──────────────────────────────────────────
def conv(s):
    """그림공방 강조 1.3::낱말:: → Comfy 강조 (낱말:1.48). Anima는 강조를 조금 더 세게 줘야 들린다."""
    s = (s or "").replace("(", r"\(").replace(")", r"\)")

    def one(m):
        w, body = float(m.group(1)), m.group(2).strip(" ,")
        if not body:
            return ""
        w = min(2.2, 1 + (w - 1) * 1.6) if w > 1 else w
        return body if abs(w - 1) < 0.01 else f"({body}:{w:.2f})"
    return re.sub(r"(\d+(?:\.\d+)?)::(.*?)::", one, s)


def tags(s):
    """쉼표로 나누되 괄호 안의 쉼표는 지킨다"""
    out, cur, depth = [], "", 0
    for ch in s + ",":
        if ch == "," and depth == 0:
            if cur.strip():
                out.append(cur.strip())
            cur = ""
            continue
        depth += ch == "(" and not cur.endswith("\\")
        depth -= ch == ")" and not cur.endswith("\\")
        cur += ch
    return out


def join(*parts):
    seen, out = set(), []
    for part in parts:
        for t in tags(conv(part)):
            if t.lower() not in seen:
                seen.add(t.lower())
                out.append(t)
    return ", ".join(out)


def drop(s, words):
    return ", ".join(t for t in tags(s) if t not in words)


def plain(s):
    """강조 없이 맨 태그만: 1.3::x:: · (x:1.3) 모두 벗긴다 (참고 설명문·학습 설명문용)"""
    s = re.sub(r"\d+(?:\.\d+)?::(.*?)::", r"\1", s or "")
    s = re.sub(r"\(([^()]*?):\d+(?:\.\d+)?\)", r"\1", s)
    return ", ".join(tags(s.replace("\\(", "(").replace("\\)", ")")))


def ref_caption(prj, c, nude=False):
    """참고 그림 설명문: 성별 + 외모 (+ 옷) 맨 태그.
    옷을 설명문에 적으면 참고 그림의 옷이 '이 사람의 일부'로 읽혀 알몸 장면에서도 로브가 남는다.
    그래서 알몸 장면(nude)에서는 옷을 빼고 외모만 적는다 — 세기를 낮추거나 cs 모드로 바꿔도 안 벗겨지고, 설명문이 열쇠였다"""
    p = prj.people[c]
    sex = "1boy, solo, male focus" if p["sex"] == "m" else "1girl, solo"
    parts = (sex, p["looks"], p.get("tone", "")) if nude else (sex, p["looks"], p.get("tone", ""), p["outfit"])
    return plain(", ".join(x for x in parts if x))


def build_ref(prj, c, nude=False):
    """이 인물의 참고 설정 (SnapRef). 없거나 꺼져 있으면 None. nude 면 설명문에서 옷을 뺀다"""
    if not prj.ref_active(c):
        return None
    p, cfg = prj.people[c], prj.data["settings"]
    return {"path": prj.ref_path(c), "caption": ref_caption(prj, c, nude), "strength": float(p.get("refW", cfg["refW"])),
            "mode": cfg.get("refMode", "char"), "adapter": cfg.get("refAdapter", "snapref_v3.safetensors"), "fidelity": float(cfg.get("refFidelity", 1.0))}


def eye_tags(looks):
    """외모 말 중 눈 색 부분만 (강조 그대로): `1.4::grey eyes, same colored eyes::` 같은 묶음은 통째로, 맨 태그는 `eyes` 든 것만"""
    out = []

    def grab(m):
        if "eyes" in m.group(0).lower():
            out.append(m.group(0))
        return ""
    rest = re.sub(r"\d+(?:\.\d+)?::.*?::", grab, looks or "")
    out += [t for t in tags(rest) if "eyes" in t.lower()]
    return ", ".join(out)


FRAMING = {"upper body", "cowboy shot", "full body", "portrait", "straight-on", "facing viewer", "from side", "from above", "from below",
           "from behind", "pov", "profile", "head and shoulders visible", "standing", "sitting", "lying", "simple background", "white background"}


def scene_has(prj, c, n, want):
    """인물 c 의 장면 n 말(인물별 덮어쓰기 포함)에 want 중 한 태그라도(맨 태그 기준) 들어 있나"""
    want = {t.lower() for t in tags(want or "")}
    if not want or n not in prj.scenes:
        return False
    s = prj.scenes[n]
    t = s.get("per", {}).get(c, {}).get("scene", s.get("scene", ""))
    have = {plain(x).lower() for x in tags(t)}
    have |= {w.strip().lower() for x in have for w in x.split(",")}
    return bool(want & have)


def scene_needs_alt(prj, c, n):
    """장면 말에 settings.altFor 태그가 들어 있으면 보조(base) 모델로 뽑는다"""
    return scene_has(prj, c, n, prj.data["settings"].get("altFor", ""))


EYES_HIDDEN = "closed eyes, eyes closed, sleeping"
EYE_WORD = re.compile(r"eyes|iris|tareme|tsurime|eyelash", re.I)


def scene_hides_eyes(prj, c, n):
    """눈을 감는 장면인가 (closed eyes · sleeping)"""
    return scene_has(prj, c, n, EYES_HIDDEN)


def drop_eye_tags(s):
    """눈 색·눈매·홍채 태그를 뺀다 (`closed eyes` 는 남긴다). 1.3::…:: 묶음은 묶음째로.
    눈을 감는 장면에 `brown eyes, tareme, detailed iris, gradient eyes` 가 같이 들어가면 base 든 Turbo 든 눈을 뜬다 —
    감은 눈이 안 되던 건 모델 탓이 아니라 이 태그들 탓이었다(같은 시드로 확인)"""
    def grab(m):
        return "" if EYE_WORD.search(m.group(0)) and "closed eyes" not in m.group(0).lower() else m.group(0)
    s = re.sub(r"\d+(?:\.\d+)?::.*?::", grab, s or "")
    return ", ".join(t for t in tags(s) if not (EYE_WORD.search(t) and "closed eyes" not in t.lower()))


def face_scene(prj, c, n):
    """얼굴 다듬기용 장면 말: 장면의 표정·시선 태그는 남기고 구도·자세 태그만 뺀다 (안 그러면 다듬은 얼굴이 무표정이 된다)"""
    s = prj.scenes[n]
    t = s.get("scene", "")
    t = s.get("per", {}).get(c, {}).get("scene", t)
    if prj.people[c]["sex"] == "m":
        t = drop(t, set(s.get("maleRemove", [])))
    return ", ".join(x for x in tags(t) if plain(x).lower() not in FRAMING)


def build(prj, c, n, use_ref=None):
    """인물 c · 장면 n 의 (긍정, 부정) 프롬프트.
    참고 그림이 켜져 있으면(use_ref) 외모·옷은 프롬프트에서 빼고 참고 설명문으로 보내며, 그림체 말에서 refDrop 태그를 뺀다"""
    p, s, cfg = prj.people[c], prj.scenes[n], prj.data["settings"]
    if use_ref is None:
        use_ref = prj.ref_active(c)
    t = {k: s.get(k, "") for k in ("people", "background", "scene", "negative")}
    t.update(s.get("per", {}).get(c, {}))
    who, scene, neg = t["people"], t["scene"], t["negative"]
    if p["sex"] == "m":
        who = who.replace("1girl", "1boy")
        scene = drop(scene, set(s.get("maleRemove", [])))
        neg = drop(neg, {"1boy", "multiple boys"})
    nude = s.get("nude")
    style = cfg["style"]
    if use_ref:
        style = drop(style, set(tags(cfg.get("refDrop", ""))))
        # 눈 색 태그만은 프롬프트에도 남긴다: 참고만으로는 눈 크게 뜬 표정·작은 얼굴에서 좌우 색이 갈라진다(69장 중 7장꼴)
        looks, outfit = eye_tags(p["looks"]), ""
    else:
        looks, outfit = p["looks"], ("" if nude else p["outfit"])
    tone = p.get("tone", "")
    if scene_hides_eyes(prj, c, n):           # 눈 감는 장면: 외모·톤·그림체에서 눈 색·눈매·홍채 태그를 전부 뺀다 (안 빼면 눈을 뜬다)
        looks, tone, style = drop_eye_tags(looks), drop_eye_tags(tone), drop_eye_tags(style)
    pos = join(cfg["quality"], "" if nude else "safe", who, cfg["trigger"] if cfg.get("lora") else "", p.get("ltrig", "") if p.get("lora") else "", looks, tone,
               outfit, t["background"], scene, style)
    negative = join(cfg["negative"], p["negative"], neg, "" if nude else "nsfw, nude")
    return pos, negative


def bind_sentence(me, other):
    """2인 참조 장면에서 옷의 주인을 문장으로 묶는다(Anima 의 Qwen3 인코더는 문장을 읽는다).
    키스 장면 시험: 태그만으로는 여자 겉옷이 남자에게 번지고 여자 정체성도 흔들렸는데, 이 문장이 여자 쪽(갑옷·포니테일)을 가장 잘 지켰다.
    망토·모피·갑옷 같은 큰 겉옷이 남자에게 넘어가는 것까지는 못 막는다."""
    who = lambda p: "woman" if p.get("sex") == "f" else "man"
    return (f"The {who(me)} wears {plain(me.get('outfit', ''))}. "
            f"The {who(other)} wears only {plain(other.get('outfit', ''))}, with no cloak, no fur and no armor.")


def build_refgen(prj, c):
    """전신 참고 그림을 새로 만들 때의 프롬프트 (외모·옷은 프롬프트로, 지금 참고 그림이 있으면 그것도 함께 읽는다)"""
    p, cfg = prj.people[c], prj.data["settings"]
    sex = "1boy, solo, male focus" if p["sex"] == "m" else "1girl, solo"
    style = drop(cfg["style"], set(tags(cfg.get("refDrop", "")))) if prj.ref_active(c) else cfg["style"]
    pos = join(cfg["quality"], "safe", sex, cfg["trigger"] if cfg.get("lora") else "", p["looks"], p.get("tone", ""), p["outfit"],
               # 강조는 1.4::말:: 꼴로 (join 이 괄호를 글자로 바꿔 버려서 (full body:1.3) 꼴은 먹지 않는다).
               # 허리 위 그림으로 학습한 LoRA 는 전신을 세게 불러야 발까지 나온다.
               "1.4::full body::, wide shot, standing, arms at sides, straight-on, facing viewer, neutral expression, closed mouth, looking at viewer, "
               "simple background, white background, soft lighting, feet visible, shoes", style)
    negative = join(cfg["negative"], p["negative"], "nsfw, nude, cropped legs, cropped feet, from side, from behind, dynamic pose, sitting, "
                    "1.3::upper body, cowboy shot, portrait::, lower body out of frame")
    return pos, negative
