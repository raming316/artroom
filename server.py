# -*- coding: utf-8 -*-
"""그림공방 — 켜기: python -I server.py  →  http://127.0.0.1:8200  (포트는 config.json)
이 컴퓨터(127.0.0.1)와 config.json 의 allow_nets 대역(기본 Tailscale 100.64.0.0/10 — 폰에서 http://<이 컴퓨터의 Tailscale IP>:8200/m)에서만 받는다.
그 밖의 주소에서 오면 403. 집 와이파이에서 폰으로 보려면 allow_nets 에 "192.168.0.0/16" 같은 대역을 더한다.
config.json 이 없으면 설정 화면(setup.html)만 보여 준다."""
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")
import backup  # noqa: E402
import check  # noqa: E402
import comfy  # noqa: E402
import config  # noqa: E402
import data  # noqa: E402
import export  # noqa: E402
from censor import Censor  # noqa: E402
from data import LOCK, PROJECTS, build  # noqa: E402

HERE = Path(__file__).resolve().parent
CFG = config.apply()                      # 모듈 경로를 config.json 으로 맞춘다 (없으면 비어 있는 채)
PORT = int(os.environ.get("ARTROOM_PORT") or CFG["port"])   # ARTROOM_PORT 환경 변수로 임시로 바꿀 수 있다(시험용)
READY = config.ready(CFG)
Q = comfy.Queue()
PY = sys.executable
ALLOW_NETS = []


def set_allow(nets):
    global ALLOW_NETS
    ALLOW_NETS = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
    for n in nets or []:
        try:
            ALLOW_NETS.append(ipaddress.ip_network(n, strict=False))
        except ValueError:
            print("allow_nets 에 잘못된 대역:", n, flush=True)


set_allow(CFG.get("allow_nets"))


def allowed(ip):
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        return any(a in n for n in ALLOW_NETS)
    except ValueError:
        return False


def tailscale_ip():
    """이 컴퓨터의 Tailscale IPv4 (없으면 빈 문자열). 켜질 때 한 번 안내용"""
    exe = shutil.which("tailscale") or next((p for p in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
                                                       Path(os.environ.get("LOCALAPPDATA", "")) / "Tailscale" / "tailscale.exe") if p.is_file()), None)
    if not exe:
        return ""
    try:
        out = subprocess.run([str(exe), "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        return out[0].strip() if out else ""
    except Exception:  # noqa: BLE001
        return ""


def lan_ips():
    """이 컴퓨터의 사설 IPv4 들 (설정 화면 안내용)"""
    import socket
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip).is_private and not ip.startswith("127."):
                out.add(ip)
    except OSError:
        pass
    return sorted(out)


class Job:
    """오래 걸리는 일(검열 전부 · 인물 학습)을 한 번에 하나씩 뒤에서 돌린다."""

    def __init__(self):
        self.name, self.msg, self.done, self.total, self.running, self.log, self.t0 = "", "", 0, 0, False, [], 0
        self.stop = False                   # POST /api/job/stop 이 켠다 · 긴 일(점검 · 검열)이 다음 장 전에 본다

    def state(self):
        return {"name": self.name, "msg": self.msg, "done": self.done, "total": self.total, "running": self.running,
                "sec": round(time.time() - self.t0) if self.running else 0, "log": self.log[-8:], "stopping": self.stop and self.running}

    def start(self, name, fn):
        if self.running:
            raise RuntimeError(f"지금 「{self.name}」이 돌고 있어요")
        self.name, self.msg, self.done, self.total, self.running, self.log, self.t0 = name, "", 0, 0, True, [], time.time()
        self.stop = False

        def run():
            try:
                fn(self)
                self.msg = self.msg or "끝"
            except Exception as e:  # noqa: BLE001
                self.msg = "실패: " + str(e)[:300]
                self.log.append(self.msg)
            finally:
                self.running = False
                Q.hold = False
        threading.Thread(target=run, daemon=True).start()


JOB = Job()


def censor_all(p, only_missing):
    def fn(job):
        cz = Censor(p)
        todo = [(c, n) for c, x in p.people.items() for n in p.scenes
                if p.needs_censor(n) and p.picked_path(c, n) and (not only_missing or p.cen_state(c, n) in ("", "stale"))]
        job.total = len(todo)
        for c, n in todo:
            if job.stop:
                job.msg = f"검열 {job.done}장에서 멈춤"
                return
            job.msg = f"{p.people[c]['name']} {n}"
            try:
                cz.run(c, n, redo=True)
            except Exception as e:  # noqa: BLE001
                job.log.append(f"{c} {n}: {str(e)[:120]}")
            job.done += 1
        job.msg = f"검열 {job.done}장 끝"
    return fn


def check_run(p, whos, redo, pairs=None):
    def fn(job):
        check.run(p, whos, job=job, redo=redo, pairs=pairs)
    return fn


TRAIN_PY = HERE / "선택기능_인물LoRA학습" / "train_person.py"


def train_person(p, code, steps, source):
    def fn(job):
        if not TRAIN_PY.is_file():
            raise RuntimeError("인물 LoRA 학습은 선택 기능이에요 (선택기능_인물LoRA학습\\README.md 를 보고 설치하세요)")
        Q.hold = True                       # 학습 중엔 그림 뽑기를 멈춘다 (그래픽카드 하나)
        job.total = steps
        args = [PY, "-I", str(TRAIN_PY), p.id, code, "--steps", str(steps), "--source", source]
        pr = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                              creationflags=subprocess.CREATE_NO_WINDOW, cwd=str(HERE))
        result = None
        logf = Path(CFG["data_root"]) / "_train" / "person" / f"{p.id}_{code}" / "log.txt"

        def tail():
            import re
            while pr.poll() is None:
                try:
                    t = logf.read_text(encoding="utf-8", errors="replace")
                    m = re.findall(r"steps:\s+\d+%\|[^|]*\|\s*(\d+)/(\d+)", t)
                    if m:
                        job.done, job.total = int(m[-1][0]), int(m[-1][1])
                        job.msg = f"{p.people[code]['name']} 학습 {job.done}/{job.total}"
                except OSError:
                    pass
                time.sleep(5)
        threading.Thread(target=tail, daemon=True).start()
        for line in pr.stdout:
            line = line.strip()
            if line:
                job.log.append(line[:200])
                if line.startswith("{"):
                    try:
                        result = json.loads(line)
                    except ValueError:
                        pass
        pr.wait()
        if result:
            with LOCK:
                p.people[code]["lora"], p.people[code]["ltrig"] = result["lora"], result["ltrig"]
                p.people[code].setdefault("loraW", 0.8)
                p.save()
            job.msg = f"{p.people[code]['name']} LoRA 완성 · 다음 장부터 자동 적용"
        else:
            job.msg = f"학습 실패 (끝 코드 {pr.returncode}) · {logf}"
    return fn


def thumb(path, size=320):
    from PIL import Image
    t = path.parent / ".thumb" / (path.stem + ".webp")
    if not t.exists() or t.stat().st_mtime < path.stat().st_mtime:
        t.parent.mkdir(exist_ok=True)
        im = Image.open(path).convert("RGB")
        im.thumbnail((size, size))
        im.save(t, "WEBP", quality=82)
    return t


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def prj(self, q):
        """?p=작품코드. 없거나 모르는 코드면 첫 작품"""
        pid = q.get("p", [""])[0]
        if pid in PROJECTS:
            return PROJECTS[pid]
        if not PROJECTS:
            raise RuntimeError("작품이 하나도 없어요. 「＋」로 새 작품을 만들거나 설정에서 「예시 작품 넣기」를 누르세요")
        return next(iter(PROJECTS.values()))

    def parse_request(self):
        ok = super().parse_request()
        if ok and not allowed(self.client_address[0]):      # 허용 대역 밖은 아무것도 주지 않는다
            self.send_error(403, "forbidden")
            return False
        return ok

    def setup_info(self):
        c = dict(config.read()) if config.PATH.is_file() else {}
        return {"config": config.fill(c) if c else {**config.DEFAULT}, "exists": config.PATH.is_file(), "ready": READY, "path": str(config.PATH),
                "tailscale": tailscale_ip(), "lan": lan_ips(), "port": PORT, "projects": sorted(PROJECTS),
                "sample": (HERE / "예시_작품" / "sample" / "project.json").is_file()}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            if u.path == "/setup" or (not READY and u.path in ("/", "/m")):
                return self.send(200, (HERE / "setup.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/setup":           # 설정 화면이 읽는다
                return self.send(200, self.setup_info())
            if not READY:
                return self.send(503, {"error": "설정이 아직 안 됐어요 (/setup)"})
            if u.path == "/":
                return self.send(200, (HERE / "app.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/m":                   # 폰용 화면 (Tailscale 등 허용 대역에서)
                return self.send(200, (HERE / "phone.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api/projects":
                return self.send(200, [{"id": p.id, "name": p.data["name"]} for p in PROJECTS.values()])
            if u.path == "/api/project":
                p = self.prj(q)
                return self.send(200, {"id": p.id, "name": p.data["name"], "people": p.data["people"], "scenes": p.data["scenes"],
                                       "settings": p.data["settings"], "status": p.status(), "loras": comfy.loras(), "models": comfy.models(),
                                       "refs": {c: p.ref_info(c) for c in p.people}})
            if u.path == "/api/free":            # 자유 뽑기 결과 목록 (새것부터)
                comfy.FREE_DIR.mkdir(parents=True, exist_ok=True)
                out = []
                for f in sorted(comfy.FREE_DIR.glob("*.png"), key=lambda x: x.stat().st_mtime, reverse=True)[:int(q.get("n", ["120"])[0])]:
                    m = data.read(f.with_suffix(".json"), {})
                    out.append({"file": f.name, "prompt": m.get("prompt", ""), "seed": m.get("seed"), "ref": m.get("ref") and True, "refWho": m.get("refWho", ""),
                                "size": m.get("size"), "sec": m.get("sec"), "t": int(f.stat().st_mtime),
                                "lora": m.get("freeLora", ""), "loraW": m.get("freeLoraW"), "model": m.get("model", ""), "alt": m.get("alt", False)})
                return self.send(200, out)
            if u.path == "/freeimg":             # ?f=파일 [&t=1 썸네일]
                f = comfy.FREE_DIR / Path(q["f"][0]).name
                if not f.is_file():
                    return self.send(404, {"error": "없음"})
                if q.get("t"):
                    return self.send(200, thumb(f, 420).read_bytes(), "image/webp")
                return self.send(200, f.read_bytes(), "image/png")
            if u.path == "/api/ref":             # 한 사람의 참고 그림 정보 + 설명문
                p = self.prj(q)
                c = q["c"][0]
                return self.send(200, {**p.ref_info(c), "caption": data.ref_caption(p, c)})
            if u.path == "/refimg":              # ?c=&f=base.png|base_prev.png|cands/파일
                p = self.prj(q)
                f = p.ref_dir(q["c"][0]) / q.get("f", ["base.png"])[0]
                if not f.is_file() or ".." in q.get("f", [""])[0]:
                    return self.send(404, {"error": "없음"})
                if q.get("t"):
                    return self.send(200, thumb(f, 480).read_bytes(), "image/webp")
                return self.send(200, f.read_bytes(), "image/png")
            if u.path == "/api/status":
                p = self.prj(q)
                return self.send(200, {"status": p.status(), "queue": Q.state(), "job": JOB.state(), "backup": backup.LAST.get(p.id)})
            if u.path == "/api/candidates":
                p = self.prj(q)
                c, n = q["c"][0], int(q["n"][0])
                out = []
                for f in p.index.get((c, n), []):
                    meta = data.read(p.folder(c, n) / (Path(f).stem + ".json"), {})
                    out.append({"file": f, "seed": meta.get("seed"), "sec": meta.get("sec"), "lora": meta.get("lora"),
                                "ref": meta.get("ref"), "refW": meta.get("refW")})
                return self.send(200, {"files": out, "pick": p.picks.get(c, {}).get(str(n), ""), "prompt": build(p, c, n),
                                       "adult": p.needs_censor(n), "cen": p.cen_state(c, n)})
            if u.path == "/api/censor":
                p = self.prj(q)
                return self.send(200, Censor(p).state(q["c"][0], int(q["n"][0])))
            if u.path == "/api/check":           # ?c=&n=  한 번호의 1차 점검 결과(대표 후보 기준) + 표시
                p = self.prj(q)
                c, n = q["c"][0], int(q["n"][0])
                return self.send(200, {"check": p.check_of(c, n), "flag": p.flags.get(c, {}).get(str(n), ""), "ready": check.ready()})
            if u.path in ("/img", "/thumb"):
                p = self.prj(q)
                f = p.folder(q["c"][0], int(q["n"][0])) / q["f"][0]
                if not f.is_file() or f.suffix != ".png":
                    return self.send(404, {"error": "없음"})
                if u.path == "/thumb":
                    return self.send(200, thumb(f).read_bytes(), "image/webp")
                return self.send(200, f.read_bytes(), "image/png")
            if u.path in ("/pimg", "/cimg", "/cmask"):
                p = self.prj(q)
                c, n = q["c"][0], int(q["n"][0])
                if u.path == "/pimg":
                    f = p.picked_path(c, n)
                    if not (f and f.is_file()):
                        return self.send(404, {"error": "없음"})
                    w = int(q.get("w", [0])[0] or 0)
                    if w:   # 폰 검열용 줄인 그림 (webp) — 원본 크기는 X-Orig 머리에 "가로x세로" 로 준다 (마스크 좌표는 원본 기준)
                        import io
                        from PIL import Image
                        im = Image.open(f)
                        ow, oh = im.size
                        im = im.convert("RGB")
                        im.thumbnail((w, w))
                        b = io.BytesIO()
                        im.save(b, "WEBP", quality=85)
                        body = b.getvalue()
                        self.send_response(200)
                        self.send_header("Content-Type", "image/webp")
                        self.send_header("Content-Length", str(len(body)))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("X-Orig", f"{ow}x{oh}")
                        self.send_header("Access-Control-Expose-Headers", "X-Orig")
                        self.end_headers()
                        return self.wfile.write(body)
                    return self.send(200, f.read_bytes(), "image/png")
                P = Censor(p).paths(c, n)
                f = P["webp"] if u.path == "/cimg" else P["mask"]
                return self.send(200, f.read_bytes(), "image/webp" if u.path == "/cimg" else "image/png") if f.is_file() else self.send(404, {"error": "없음"})
            return self.send(404, {"error": "없음"})
        except Exception as e:  # noqa: BLE001
            return self.send(500, {"error": str(e)[:300]})

    def do_POST(self):
        global CFG, READY
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            b = self.body()
            if u.path == "/api/setup/check":     # 설정 화면 「확인」: 경로마다 있는지 · 필요한 파일이 있는지
                return self.send(200, config.check(b))
            if u.path == "/api/setup/save":      # 설정 저장 → 바로 적용 (서버 재시작 없이). {"config": {...}, "sample": true}
                r = config.check(b.get("config", {}))
                if not r["ready"]:
                    return self.send(400, {"error": "필수 항목(자료 폴더 · ComfyUI 폴더)이 아직 안 맞아요", "check": r})
                with LOCK:
                    CFG = config.save(b.get("config", {}))
                    config.apply(CFG)
                    set_allow(CFG.get("allow_nets"))
                    if b.get("sample"):
                        config.copy_sample(CFG)
                    data.load_all()
                    READY = True
                return self.send(200, {"ok": True, "projects": sorted(PROJECTS), "port": PORT,
                                       "restart": int(CFG["port"]) != PORT})   # 포트를 바꿨으면 다시 켜야 적용
            if u.path == "/api/setup/sample":    # 예시 작품을 자료 폴더에 넣는다
                if not READY:
                    return self.send(400, {"error": "먼저 설정을 저장하세요"})
                with LOCK:
                    ok = config.copy_sample(CFG)
                    data.load_all()
                return self.send(200, {"ok": True, "copied": ok, "projects": sorted(PROJECTS)})
            if not READY:
                return self.send(503, {"error": "설정이 아직 안 됐어요 (/setup)"})
            if u.path == "/api/project/new":     # {"id":, "name":, "people": "코드 | 이름 | f/m | 팀 | 외모 | 옷 | 부정", "scenesFrom": 작품코드|""}
                with LOCK:
                    people = data.parse_people(b.get("people", ""))
                    np_ = data.new_project(b["id"].strip(), b.get("name", "").strip() or b["id"], people, b.get("scenesFrom") or "")
                return self.send(200, {"id": np_.id, "people": len(people), "scenes": len(np_.data["scenes"])})
            p = self.prj(q)
            if u.path == "/api/queue":          # {"pairs": [[c, n], …]} 또는 {"who": [...], "codes": [...], "onlyEmpty": true, "noPick": true, "count": 1}
                pairs = [(c, int(n)) for c, n in b.get("pairs", [])]
                if "who" in b:
                    for c in b["who"]:
                        for n in b.get("codes") or sorted(p.scenes):
                            n = int(n)
                            if not p.fits(p.people[c], p.scenes[n]) or n in p.people[c].get("skip", []):
                                continue
                            if b.get("onlyEmpty") and (c, n) in p.index:
                                continue
                            if b.get("noPick") and p.picks.get(c, {}).get(str(n)):
                                continue
                            pairs.append((c, n))
                k = max(1, min(8, int(b.get("count", 1))))
                extra = b.get("extra") or None          # {"vary": 파일, "denoise":} · {"face": 파일, "denoise":} · {"seed":}
                added = 0
                for i in range(k):
                    added += Q.add(p, pairs, dup=i > 0, extra=extra)
                return self.send(200, {"added": added, "queue": Q.state()})
            if u.path == "/api/backup":
                return self.send(200, backup.backup(p))
            if u.path == "/api/free/queue":      # {"prompt":, "negative":, "count": 1, "size": [w,h], "ref": 인물코드|"", "nsfw": false, "seed":, "steps":, "lora": 파일|"none"|"", "loraW":, "alt": false}
                fr = {k: b[k] for k in ("prompt", "negative", "size", "ref", "nsfw", "steps", "lora", "loraW", "alt") if k in b}
                if not fr.get("prompt", "").strip():
                    return self.send(400, {"error": "태그를 적어 주세요"})
                if fr.get("ref"):
                    fr["refWho"] = p.people.get(fr["ref"], {}).get("name", fr["ref"])
                extra = {"free": fr}
                if b.get("seed"):
                    extra["seed"] = int(b["seed"])
                k = max(1, min(12, int(b.get("count", 1))))
                added = sum(Q.add(p, [("_free", -1)], dup=True, extra=extra) for _ in range(k))
                return self.send(200, {"added": added, "queue": Q.state()})
            if u.path == "/api/free/trash":      # {"f": 파일}
                f = comfy.FREE_DIR / Path(b["f"]).name
                if f.is_file():
                    dst = comfy.FREE_DIR / "trash"
                    dst.mkdir(exist_ok=True)
                    shutil.move(f, dst / f.name)
                    if f.with_suffix(".json").exists():
                        shutil.move(f.with_suffix(".json"), dst / f.with_suffix(".json").name)
                return self.send(200, {"ok": True})
            if u.path == "/api/ref/make":        # {"c":, "count": 3} 전신 참고 그림 후보를 줄에 넣는다
                c, k = b["c"], max(1, min(6, int(b.get("count", 3))))
                added = sum(Q.add(p, [(c, -1)], dup=True, extra={"ref": True}) for _ in range(k))
                return self.send(200, {"added": added, "queue": Q.state()})
            if u.path == "/api/ref/set":         # {"c":, "cand": [n, 파일]} | {"refcand": 파일} | {"data": "data:image/png;base64,…"}
                c = b["c"]
                if "cand" in b:
                    n, f = b["cand"]
                    src, kind = p.folder(c, int(n)) / f, "comfy"
                elif "refcand" in b:
                    src, kind = p.ref_dir(c) / "cands" / Path(b["refcand"]).name, "comfy"
                elif b.get("data"):
                    import base64
                    raw = base64.b64decode(b["data"].split(",", 1)[-1])
                    up = p.ref_dir(c) / "upload.png"
                    up.parent.mkdir(parents=True, exist_ok=True)
                    from PIL import Image
                    import io
                    Image.open(io.BytesIO(raw)).convert("RGB").save(up, "PNG")
                    src, kind = up, "upload"
                else:
                    return self.send(400, {"error": "무엇을 참고로 쓸지 주세요"})
                if not src.is_file():
                    return self.send(404, {"error": "파일이 없어요"})
                with LOCK:
                    p.set_ref(c, src, kind)
                return self.send(200, p.ref_info(c))
            if u.path == "/api/ref/face":        # {"c":, "f": cands 파일, "denoise": 0.45}  참고 후보의 얼굴만 다시 그려 {이름}f.png 로
                c, f = b["c"], Path(b["f"]).name
                if not (p.ref_dir(c) / "cands" / f).is_file():
                    return self.send(404, {"error": "파일이 없어요"})
                args = [PY, "-I", str(HERE / "ref_face.py"), p.id, c, f, "--denoise", str(float(b.get("denoise", 0.45)))]
                subprocess.Popen(args, creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:                              # Comfy 줄에 몇 장이 앞서 있는지 알려 준다 (여러 명 연달아 누르면 한 장 50초씩 기다린다)
                    ahead = len(comfy.api("/queue").get("queue_pending", [])) + len(comfy.api("/queue").get("queue_running", []))
                except Exception:
                    ahead = 0
                return self.send(200, {"ok": True, "msg": f"얼굴을 다시 그리는 중 (한 장 50초쯤{f', 앞에 {ahead}장 대기' if ahead else ''}). 끝나면 참고 후보에 f 붙은 그림이 떠요"})
            if u.path == "/api/ref/trash":       # {"c":, "f": cands/파일}  참고 후보 지우기
                c = b["c"]
                f = p.ref_dir(c) / "cands" / Path(b["f"]).name
                if f.is_file():
                    dst = p.dir / "trash" / "refs" / c
                    dst.mkdir(parents=True, exist_ok=True)
                    shutil.move(f, dst / f.name)
                    if f.with_suffix(".json").exists():
                        shutil.move(f.with_suffix(".json"), dst / f.with_suffix(".json").name)
                return self.send(200, p.ref_info(c))
            if u.path == "/api/queue/clear":
                Q.clear()
                return self.send(200, Q.state())
            if u.path == "/api/queue/pause":
                Q.paused = bool(b.get("paused"))
                return self.send(200, Q.state())
            if u.path == "/api/job/stop":        # {}  돌고 있는 긴 일(1차 점검 · 검열 전부)을 다음 장에서 멈춘다 (한 것은 저장됨)
                JOB.stop = JOB.running
                return self.send(200, JOB.state())
            if u.path == "/api/pick":            # {"c":, "n":, "file": ""}
                with LOCK:
                    p.picks.setdefault(b["c"], {})[str(b["n"])] = b.get("file", "")
                    p.save_picks()
                return self.send(200, {"ok": True})
            if u.path == "/api/pick/auto":       # {"who": [코드…]|없음=전부, "mode": "single"(후보 하나뿐인 번호만)|"latest"(가장 최근 후보), "dry": true(세기만)}
                mode, dry = b.get("mode", "single"), bool(b.get("dry"))
                whos = b.get("who") or list(p.people)
                done, skipped = [], 0
                with LOCK:
                    for c in whos:
                        per = p.people[c]
                        for (cc, n), fs in p.index.items():
                            if cc != c or n in per.get("skip", []) or p.picks.get(c, {}).get(str(n)):
                                continue
                            if mode == "single" and len(fs) != 1:
                                skipped += 1
                                continue
                            done.append([c, n, fs[-1]])
                            if not dry:
                                p.picks.setdefault(c, {})[str(n)] = fs[-1]
                    if not dry and done:
                        p.save_picks()
                return self.send(200, {"ok": True, "picked": len(done), "skipped": skipped, "dry": dry, "items": done[:200]})
            if u.path == "/api/flag":            # {"c":, "n":, "on": true, "why": ""}  「다시」 표시 켜고 끄기
                p.flag(b["c"], int(b["n"]), bool(b.get("on", True)), b.get("why", ""))
                return self.send(200, {"ok": True, "flagged": len(p.flagged())})
            if u.path == "/api/flag/queue":      # {"who": [코드…]|없음=전부, "count": 1}  표시한 번호를 전부 다시 뽑기
                whos = set(b.get("who") or p.people)
                pairs = [(c, n) for c, n in p.flagged() if c in whos]
                k = max(1, min(4, int(b.get("count", 1))))
                added = sum(Q.add(p, pairs, dup=True) for _ in range(k))
                return self.send(200, {"added": added, "pairs": len(pairs), "queue": Q.state()})
            if u.path == "/api/check/run":       # {"who": [코드…]|없음=전부, "redo": false} 또는 {"pairs": [[c, n]…]}(그 번호만, 항상 다시)  1차 점검(뒤에서 돈다)
                if not check.ready():
                    return self.send(400, {"error": f"점검 모델이 없어요 ({check.MODEL_DIR}\\model.onnx — 설정 화면의 「WD 태거 폴더」 확인)"})
                whos = b.get("who") or list(p.people)
                pairs = [(c, int(n)) for c, n in b["pairs"]] if b.get("pairs") else None
                try:
                    JOB.start("1차 점검", check_run(p, whos, bool(b.get("redo")), pairs))
                except RuntimeError as e:
                    return self.send(400, {"error": str(e)})
                return self.send(200, {"ok": True, "who": len(whos)})
            if u.path == "/api/check/rescore":   # {"who": [코드…]|없음=전부}  저장된 태그로 다시 판정(기준을 고친 뒤)
                with LOCK:
                    n, found = check.rescore(p, b.get("who"))
                return self.send(200, {"ok": True, "n": n, "sus": found})
            if u.path == "/api/check/flag":      # {"who": [코드…]|없음=전부}  의심이 있는 번호를 전부 「다시」로 표시
                whos = set(b.get("who") or p.people)
                k = 0
                with LOCK:
                    for (c, n) in list(p.index):
                        if c not in whos:
                            continue
                        ck = p.check_of(c, n)
                        if ck and ck.get("issues") and not p.flags.get(c, {}).get(str(n)):
                            p.flags.setdefault(c, {})[str(n)] = "의심: " + " · ".join(ck["issues"])
                            k += 1
                    if k:
                        p.save_flags()
                return self.send(200, {"ok": True, "flagged": k})
            if u.path == "/api/trash":           # 후보 하나를 휴지통 폴더로
                c, n, f = b["c"], int(b["n"]), b["file"]
                src = p.folder(c, n) / f
                if src.is_file():
                    dst = p.dir / "trash" / c / str(n)
                    dst.mkdir(parents=True, exist_ok=True)
                    shutil.move(src, dst / f)
                    if src.with_suffix(".json").exists():
                        shutil.move(src.with_suffix(".json"), dst / (Path(f).stem + ".json"))
                    with LOCK:
                        p.index[(c, n)] = [x for x in p.index.get((c, n), []) if x != f]
                        if not p.index[(c, n)]:
                            del p.index[(c, n)]
                        if p.picks.get(c, {}).get(str(n)) == f:
                            p.picks[c][str(n)] = ""
                            p.save_picks()
                return self.send(200, {"ok": True})
            if u.path == "/api/settings":
                with LOCK:
                    p.data["settings"].update(b)
                    p.save()
                return self.send(200, p.data["settings"])
            if u.path == "/api/person":          # {"code":, "looks"?, "outfit"?, "negative"?, "tone"?, "lora"?, "loraW"?, "skip"?}
                with LOCK:
                    x = p.people[b["code"]]
                    for k in ("looks", "outfit", "negative", "tone", "lora", "loraW", "ltrig", "skip", "name", "refOn", "refW"):
                        if k in b:
                            x[k] = b[k]
                    p.save()
                return self.send(200, x)
            if u.path == "/api/scene":           # {"code":, "scene"?, "background"?, "negative"?, "people"?, "per"?, "partner"?(장면 전체의 2인 참조 상대 코드 · "" 면 해제)}
                with LOCK:
                    s = p.scenes[int(b["code"])]
                    for k in ("people", "background", "scene", "negative", "per", "name", "partner", "duo"):   # duo: "solo"|"cap"|"" (comfy.ref_nodes)
                        if k in b:
                            s[k] = b[k]
                    p.save()
                return self.send(200, s)
            if u.path == "/api/censor/run":      # {"c":, "n":, "redo": false}
                m = Censor(p).run(b["c"], int(b["n"]), redo=bool(b.get("redo")))
                return self.send(200, Censor(p).state(b["c"], int(b["n"])) if m else {"error": "검열 대상이 아니거나 고른 그림이 없어요"})
            if u.path == "/api/censor/update":   # {"c":, "n":, "on": {}, "dilate":, "round":, "add":, "erase":, "clear":, "checked":}
                Censor(p).update(b["c"], int(b["n"]), b)
                return self.send(200, Censor(p).state(b["c"], int(b["n"])))
            if u.path == "/api/censor/all":      # {"onlyMissing": true}
                JOB.start("검열 전부", censor_all(p, b.get("onlyMissing", True)))
                return self.send(200, JOB.state())
            if u.path == "/api/export":          # {"onlyNew": true}
                r = export.export(p, b.get("onlyNew", True))
                threading.Thread(target=backup.backup, args=(p,), daemon=True).start()
                return self.send(200, r)
            if u.path == "/api/train":           # {"code":, "steps": 800, "source": "picks"}
                JOB.start("인물 학습", train_person(p, b["code"], int(b.get("steps", 800)), b.get("source", "picks")))
                return self.send(200, JOB.state())
            if u.path == "/api/comfy/start":
                return self.send(200, {"msg": comfy.start_comfy()})
            if u.path == "/api/rescan":
                p.rescan()
                return self.send(200, {"ok": True})
            return self.send(404, {"error": "없음"})
        except Exception as e:  # noqa: BLE001
            return self.send(500, {"error": str(e)[:300]})


def hourly_backup():
    while True:
        time.sleep(3600)
        for p in list(PROJECTS.values()):
            try:
                backup.backup(p)
            except Exception as e:  # noqa: BLE001
                print("백업 실패:", e, flush=True)


if __name__ == "__main__":
    import socket
    probe = socket.socket()
    busy = probe.connect_ex(("127.0.0.1", PORT)) == 0
    probe.close()
    if busy:                                    # 이미 켜져 있으면(바로가기를 두 번 눌렀을 때) 조용히 끝낸다
        print(f"그림공방이 이미 켜져 있어요: http://127.0.0.1:{PORT}", flush=True)
        sys.exit(0)
    if READY:
        data.load_all()
    threading.Thread(target=hourly_backup, daemon=True).start()
    ts = tailscale_ip()
    if not READY:
        print(f"{time.strftime('%Y-%m-%d %H:%M')} 그림공방 첫 설정: http://127.0.0.1:{PORT}/setup  (config.json 이 아직 없어요)", flush=True)
    else:
        print(f"{time.strftime('%Y-%m-%d %H:%M')} 그림공방: http://127.0.0.1:{PORT}  작품 {list(PROJECTS)}"
              + (f"  · 폰: http://{ts}:{PORT}/m" if ts else "  · Tailscale 없음(폰은 allow_nets 대역에서 http://<이 PC 주소>:%d/m)" % PORT), flush=True)
    try:
        ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()   # 모든 주소에서 듣되 allowed() 로 127.0.0.1 · allow_nets 만 받는다
    except KeyboardInterrupt:
        pass
