# 선택 기능 — 인물 LoRA 학습

그림공방의 기본 길은 **참고 그림(SnapRef)** 이다. 인물마다 기준 그림 한 장을 두면 얼굴·옷이 따라오고, 외형을 바꿀 때도 그림만 바꾸면 된다. 인물 LoRA 학습은 참고 그림으로 잡히지 않는 주역이 있을 때만 쓰는 예비 기능이며, 별도 학습 환경이 필요하다.

## 필요한 것

- NVIDIA GPU, VRAM 12 GB 이상 권장 (bf16 · gradient checkpointing 기준). 학습 20~40분.
- **sd-scripts (Anima 지원판)**: `anima_train_network.py` 와 `networks/lora_anima.py` 가 들어 있는 버전. kohya-ss/sd-scripts 의 해당 브랜치를 받아 그 안내대로 전용 venv 를 만든다 (torch · bitsandbytes 등은 그쪽 요구 사항을 따른다).
- 그림공방 설정이 끝나 있을 것 (`config.json` 의 `models_dir` 에 Anima base · Qwen 인코더 · VAE 가 있어야 한다).

## 설정

이 폴더에 `train_config.json` 을 만든다.

```json
{
  "sd_scripts_dir": "D:\\sd-scripts",
  "train_python": "D:\\sd-scripts\\venv\\Scripts\\python.exe"
}
```

## 쓰는 법

1. 그림공방에서 그 인물의 옷 입은 장면을 10장 이상 고른다 (성인 장면은 자동으로 빠진다).
2. 인물 창 → 「인물 LoRA 학습 시작」. 학습 중에는 그림 뽑기가 멈춘다 (GPU 하나).
   - 명령줄: `..\.venv\Scripts\python.exe -I train_person.py {작품} {인물코드} --steps 800` (`--dry` 를 붙이면 자료만 만들고 학습은 안 한다)
3. 끝나면 `models\loras\p_{작품}_{인물}.safetensors` 가 생기고 인물 설정에 LoRA · 발동어(`{작품}_{인물}`)가 자동으로 들어간다.

## 알아 둘 것

- 학습 자료는 `{자료 폴더}\_train\person\{작품}_{인물}\` 에 모인다 (전신 + 얼굴 잘라낸 것, 설명문 .txt, person.toml, log.txt).
- 설정에 그림체 LoRA 가 있으면 그 위에 얹어서(base_weights) 학습한다.
- 다른 그림체(외부 그림)로 학습하면 그 질감과 의상까지 같이 외우는 경향이 있다. 가능하면 그림공방으로 뽑은 그림만 쓴다.
