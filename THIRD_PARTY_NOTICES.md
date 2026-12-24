# 제3자 구성 요소 고지

그림공방 자체 코드는 이 폴더의 LICENSE 를 따른다. 그림공방은 아래 프로그램 · 모델을 **포함하지 않고**, 설치 스크립트가 각 공식 배포처에서 사용자 본인의 컴퓨터로 내려받거나 사용자가 직접 받아 지정한다. 각 항목은 그 배포처의 라이선스를 따른다.

| 구성 요소 | 배포처 | 라이선스 | 비고 |
|---|---|---|---|
| ComfyUI (Windows portable) | https://github.com/comfyanonymous/ComfyUI | GPL-3.0 | 그림공방은 별도 프로세스로 HTTP API 만 부른다 |
| SnapRef ComfyUI 노드 (코드) | https://github.com/ArcAnima/SnapRef | Apache-2.0 | custom_nodes/snapref |
| Anima base v1.0 · Anima Turbo v1.2b (가중치) | https://huggingface.co/circlestone-labs/Anima | CircleStone Labs Non-Commercial License v1.2 (+ NVIDIA Open Model License) | **비상업**: 모델을 유료 서비스·수익 제품에 넣을 수 없다. 생성한 그림에는 제한이 없다 |
| SnapRef v3 어댑터 (가중치) | https://huggingface.co/0ppxnhximxr/snapref-v3 | CircleStone Labs Non-Commercial License v1.2 | Anima 파생 |
| Qwen3-0.6B-Base 텍스트 인코더 (`qwen_3_06b_base.safetensors`) | 원본 https://huggingface.co/Qwen/Qwen3-0.6B-Base · 리패키징 circlestone-labs/Anima | Apache-2.0 | |
| Qwen-Image VAE (`qwen_image_vae.safetensors`) | https://huggingface.co/Comfy-Org/Qwen-Image_ComfyUI | Apache-2.0 | |
| wd-eva02-large-tagger-v3 | https://huggingface.co/SmilingWolf/wd-eva02-large-tagger-v3 | Apache-2.0 | 1차 점검 |
| nsfw-anime-xl-x1280.pt (YOLO26 segmentation) | https://huggingface.co/01miku/anime-nsfw-segm-yolo26 | MIT (저장소 표기) · Ultralytics 로 학습한 가중치에는 AGPL-3.0 이 적용된다는 해석도 있다 | 검열 · 얼굴 찾기 |
| ntd11_anime_nsfw_segm_v5 (variant1) | https://civitai.com/models/1313556 | Civitai 모델 권한(이미지 상업 이용만 허용) · 별도 라이선스 문서 없음 | **자동 다운로드 안 함** · 선택 · 사용자가 직접 받는다 |
| Ultralytics (Python 패키지) | https://github.com/ultralytics/ultralytics | AGPL-3.0 | 검열 모델 실행 |
| onnxruntime · Pillow · NumPy · OpenCV · PyTorch | PyPI | MIT · HPND · BSD · Apache-2.0 · BSD | |
| Python | https://www.python.org | PSF License | |
| Tailscale (선택) | https://tailscale.com | 클라이언트 BSD-3 / 서비스 약관 | 폰 접속용. 그림공방과 무관한 별도 설치 |

지정 고지문:

- "The CircleStone Model is licensed by CircleStone Labs LLC under the CircleStone Non-Commercial License." (Anima · SnapRef 가중치)
- "Licensed by NVIDIA Corporation under the NVIDIA Open Model License." (Anima 의 상위 모델 Cosmos-Predict2)

이 표는 2026-12-24 에 각 배포처 페이지를 확인해 적었다. 라이선스는 바뀔 수 있으니 상업적으로 쓰기 전에는 배포처를 다시 확인한다.
