# 그림공방 — AI 도우미용 설치 안내 (Claude Code · Codex · 그 밖의 코딩 에이전트)

이 파일은 **사람이 아니라 코딩 에이전트가 읽는** 설치 지시서다. 사용자가 이 폴더를 열고 「설치해 줘」라고 하면 아래 순서대로 진행한다. 사람이 읽을 설명은 `README.md` 에 있다.

## 이게 무엇인가

ComfyUI 로 인물 × 장면 번호 그림을 뽑고 · 고르고 · 1차 점검하고 · 성인 장면은 가려서 · 내보내는 로컬 웹 도구(Python 3.11 서버 + 브라우저 화면 + 폰 화면). Windows 전용. NVIDIA GPU 가 있어야 그림이 나온다. 성인 창작용 검열 도구가 들어 있다.

## 지켜야 할 것

1. **이 폴더의 코드(.py · .html · .bat)는 고치지 않는다.** 설치가 막히면 환경(Python · 경로 · 패키지)을 고치고, 코드 버그로 보이면 사용자에게 알리고 멈춘다.
2. 모델 · 프로그램은 **`fetch_models.py` 와 `comfy_install.bat` 에 적힌 공식 배포처에서만** 받는다. 다른 미러 · 토렌트 · 재업로드본을 쓰지 않는다. Civitai 모델(ntd11)은 로그인이 필요하니 사용자가 직접 받게 안내한다(선택 항목).
3. **Anima · SnapRef 가중치는 CircleStone Labs 비상업 라이선스**다. 모델을 받기 전에 사용자에게 한 줄로 알리고 동의를 받는다(「모델을 유료 서비스에 넣을 수 없고, 생성한 그림은 자유」). `THIRD_PARTY_NOTICES.md` 참고.
4. 큰 다운로드(ComfyUI 1.9 GB · 모델 약 12 GB · torch 2.5 GB)는 시작 전에 용량과 자리를 말하고 진행한다. 디스크 여유 25 GB 미만이면 먼저 알린다.
5. 사용자의 기존 파일을 지우거나 옮기지 않는다. 이미 ComfyUI 포터블이 있으면 **그걸 쓰는지 먼저 묻는다**(모델이 거기 이미 있을 수 있다).
6. 서버 · ComfyUI 같은 오래 도는 프로세스는 에이전트의 백그라운드 작업으로 띄우지 말고, `그림공방 켜기.bat` 를 실행하거나 `Start-Process` 로 **분리해서** 띄운다(에이전트 작업이 끝날 때 같이 죽지 않게).
7. 비밀번호 · 계정 · 토큰을 묻거나 입력하지 않는다. Tailscale 로그인은 사용자가 직접 한다.

## 설치 순서

### 0. 상태 파악
- `python --version` · `py -0p`(설치된 Python 목록) · `nvidia-smi`(GPU · VRAM · 드라이버) · 디스크 여유(`Get-PSDrive`).
- 이 폴더 경로에 한글 · 공백이 있어도 된다. 다만 문제가 생기면 영문 경로(예: `D:\artroom_app\그림공방` → `D:\artroom_app\app`)로 옮기는 걸 제안한다.
- 이미 `.venv\Scripts\python.exe` 와 `config.json` 이 있으면 설치가 끝난 상태다 → 6번(켜기)로 간다.

### 1. Python 3.11 (3.12 도 됨, 3.13 은 안 됨)
- `py -3.11 -c "import sys;print(sys.executable)"` 이 되면 통과.
- 없으면 사용자에게 https://www.python.org/downloads/release/python-3119/ 의 **Windows installer (64-bit)** 를 받아 "Add python.exe to PATH" 를 켜고 설치하라고 안내한다. winget 이 있으면 `winget install Python.Python.3.11` 로 대신할 수 있다(사용자 동의 뒤).

### 2. 패키지 — `install.bat`
- 이 폴더에서 `install.bat` 를 실행한다. 대화형 `pause` 가 있으니 에이전트가 돌릴 땐 PowerShell 에서 `"" | & .\install.bat` 로 빈 입력을 준다. 10~20분.
- 하는 일: `.venv` 생성 → pip 최신화 → torch/torchvision(cu124 인덱스, 실패 시 CPU 판) → `requirements.txt`(pillow · numpy · opencv-python · onnxruntime · ultralytics) → import 확인.
- 마지막 줄이 `packages OK · torch 2.x · cuda True` 여야 한다. `cuda False` 면 NVIDIA 드라이버가 낡았거나 GPU 가 없다 → 사용자에게 알린다(검열은 CPU 로 느리게 되고, 그림 생성은 ComfyUI 쪽 CUDA 에 달려 있다).
- 실패 시 흔한 원인: 회사 프록시(pip 인덱스 접근 불가) · 긴 경로 제한(Windows 「Win32 긴 경로 사용」 켜기) · 디스크 부족.

### 3. ComfyUI + 모델
사용자에게 **둘 중 하나**를 고르게 한다.

- **(a) 이미 있는 ComfyUI 포터블**: 안에 `ComfyUI\main.py` 와 `python_embeded\python.exe` 가 있는 폴더. 그 폴더의 `ComfyUI\custom_nodes\snapref` 가 없으면 https://github.com/ArcAnima/SnapRef 의 `comfyui_nodes/snapref` 폴더를 거기에 넣는다. 모델은 `.venv\Scripts\python.exe -I fetch_models.py "{그 폴더}\ComfyUI\models"` 로 받는다(이미 있는 파일은 크기를 보고 건너뛴다). 모델이 `ComfyUI\models` 가 아닌 다른 폴더에 있으면 그 폴더를 5번의 「모델 폴더」에 적으면 된다(서버가 `extra_model_paths.yaml` 을 알아서 적는다).
- **(b) 새로 설치**: `comfy_install.bat [설치할 폴더]` 를 실행한다(폴더를 안 주면 이 폴더 옆 `ComfyUI_windows_portable`). ComfyUI portable v0.50.0 을 받아 풀고(`tar` 가 7z 를 못 풀면 7-Zip 설치 안내), SnapRef 노드를 넣고, `fetch_models.py` 로 모델을 받는다. 역시 `pause` 가 있으니 `"" | & .\comfy_install.bat` 로.
- 끝나면 `{ComfyUI}\ComfyUI\models\` 아래에 다음이 있어야 한다:
  `diffusion_models\anima-turbo-v1.2b.safetensors` · `diffusion_models\anima-base-v1.0.safetensors` · `text_encoders\qwen_3_06b_base.safetensors` · `vae\qwen_image_vae.safetensors` · `loras\snapref_v3.safetensors` · `wd14\wd-eva02-large-tagger-v3\model.onnx` + `selected_tags.csv` · `censor\nsfw-anime-xl-x1280.pt`.
- `censor\ntd11_anime_nsfw_segm_v5-variant1.pt` 는 선택: https://civitai.com/models/1313556 (v5.0-variant1 zip, 로그인 필요)을 사용자가 직접 받아 넣는다. 없어도 검열은 된다.
- 받다 끊기면 `fetch_models.py` 를 다시 돌리면 이어받는다.

### 4. 켜기
- `그림공방 켜기.bat` 를 실행한다(서버가 창 없이 뜨고 브라우저가 열린다). 에이전트가 직접 띄울 땐 `Start-Process .\.venv\Scripts\python.exe -ArgumentList '-I','server.py' -WorkingDirectory (이 폴더)` 로 분리해서 띄운다. 로그 `log\server.log`.
- 기본 포트 8200. 이미 쓰는 포트면 설정 화면에서 바꾸고 서버를 다시 켠다.

### 5. 첫 설정 화면 (http://127.0.0.1:8200/setup)
처음엔 `/` 가 설정 화면으로 간다. 사용자에게 아래를 묻거나 기본값을 제안해서 채운다. 브라우저에서 사람이 채워도 되고, 에이전트가 `POST /api/setup/check` · `POST /api/setup/save` 로 채워도 된다.

| 항목 | 넣을 값 |
|---|---|
| 작품 자료 폴더 (필수) | 여유 있는 드라이브의 새 폴더. 예 `D:\artroom`. 없으면 저장할 때 만든다 |
| ComfyUI 폴더 (필수) | 3번의 포터블 폴더 |
| 모델 폴더 | 비우면 `{ComfyUI}\ComfyUI\models`. 다른 곳이면 그 경로 |
| 검열 모델 2개 | 비우면 `{모델 폴더}\censor\…`. ntd11 이 없으면 둘째 줄은 비워 둔다 |
| WD 태거 폴더 | 비우면 `{모델 폴더}\wd14\wd-eva02-large-tagger-v3` |
| 백업 폴더 | 비우면 `{자료 폴더}\_backup`. 다른 드라이브 · OneDrive 폴더를 권한다 |
| 허용 대역 · 포트 | 기본 `100.64.0.0/10`(Tailscale) · 8200. 집 와이파이에서 폰으로 보려면 `192.168.0.0/16` 을 더한다 |
| 그림체 LoRA | 비움(없음). 사용자가 LoRA 파일을 가져오면 `loras\` 에 넣고 파일 이름을 적는다 |

- 「확인」을 눌러(또는 `/api/setup/check` 로) 필수 두 항목이 통과하는지 본다. 모델이 없다는 메시지는 어떤 파일이 빠졌는지 알려 준다.
- 「예시 작품(인물 2명 · 번호 6개)으로 시작」을 켜고 「저장하고 시작」. 본 화면으로 넘어가면 성공.

API 로 할 때의 요청 본문 예:
```json
POST /api/setup/save
{"config": {"data_root": "D:\\artroom", "comfy_dir": "D:\\ComfyUI_windows_portable", "port": 8200, "allow_nets": ["100.64.0.0/10"]}, "sample": true}
```

### 6. 동작 확인
1. `GET /api/projects` 에 `sample` 이 있다.
2. 화면 위 「설정 → Comfy 켜기」(또는 `POST /api/comfy/start`). 1~2분 뒤 상태줄의 Comfy 가 「켜짐」. 안 켜지면 `log\comfy.log`.
3. 한 장 뽑기: `POST /api/queue?p=sample` 본문 `{"pairs": [["hana", 0]], "count": 1}` → `GET /api/status?p=sample` 의 `queue.log` 에 `ok: true` 와 초 단위 시간이 찍히고 `{자료 폴더}\sample\candidates\hana\0\` 에 png 가 생긴다. RTX 4070 급에서 장당 7초 안팎, 첫 장은 모델 로딩으로 1~2분.
4. 폰 화면: `http://127.0.0.1:8200/m` 이 열린다. 실제 폰에서 보려면 7번.
5. 끝나면 사용자에게 `README.md` 의 「기본 흐름」(인물표 → 참고 그림 → 뽑기 → 고르기 → 점검 → 검열 → 내보내기)을 한 줄씩 짚어 준다.

### 7. 폰에서 보기 (선택이지만 이 도구의 핵심 흐름)
- PC 와 폰에 Tailscale 을 설치하고 같은 계정으로 로그인(사용자가 직접). 서버 로그 첫 줄 또는 설정 화면에 이 PC 의 Tailscale 주소(`100.x.x.x`)가 뜬다 → 폰에서 `http://100.x.x.x:8200/m`.
- Windows 방화벽이 켜져 있으면 관리자 PowerShell 로 한 번(사용자 동의 뒤):
  `New-NetFirewallRule -DisplayName "artroom" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8200 -RemoteAddress 100.64.0.0/10`
- Tailscale 없이 집 와이파이만 쓰려면 설정의 허용 대역에 공유기 대역을 더하고 PC 의 집 안 주소로 연다. 공용 네트워크에서는 쓰지 않도록 알린다.

## 끝났을 때 사용자에게 보고할 것
- Python 경로 · torch 버전과 cuda 여부 · ComfyUI 폴더 · 모델 폴더에 있는/없는 파일 · 자료 폴더 · 포트 · 폰 주소(있으면) · 뽑기 한 장 결과(초).
- 못 한 것과 이유(예: ntd11 미설치 · Tailscale 미설치 · cuda False).

## 자주 막히는 곳
`README.md` 의 「자주 막히는 곳」을 그대로 따른다. 요약: 설정 화면만 계속 뜸 → 필수 두 경로 확인 / Comfy 안 켜짐 → `log\comfy.log` / 그림이 안 나오고 `… not in list` → 모델 파일 누락, `fetch_models.py` 재실행 / 폰에서 403 → 허용 대역 / 한 단계 100초 → 다른 GPU 프로그램이 VRAM 을 쥐고 있음.
