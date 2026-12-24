# -*- coding: utf-8 -*-
r"""새 작품 만들기 (명령줄) — 화면의 「＋」와 같은 일을 파일로 한다.

python -I 새작품.py {작품코드} "{이름}" 인물표.txt [--from 작품코드]

인물표.txt: 한 줄에 한 사람  →  코드 | 이름 | f/m | 팀 | 외모 | 옷 | 부정(선택)
  '#' 으로 시작하는 줄은 설명. 외모·옷은 그림공방 문법(1.3::강조::) 그대로. 예시: 예시_작품\인물표_예시.txt
장면·설정은 --from 작품에서 복사(인물별 per 는 비움). --from 이 없으면 예시 작품의 장면표를 쓴다.
만든 뒤 그림공방을 켜면 바로 보인다(켜져 있으면 설정 → 「폴더 다시 읽기」).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.stdout.reconfigure(encoding="utf-8")
import config  # noqa: E402
import data  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("pid")
ap.add_argument("name")
ap.add_argument("table")
ap.add_argument("--from", dest="src", default="")
a = ap.parse_args()

if not config.ready():
    sys.exit("config.json 이 아직 없어요. 그림공방을 한 번 켜서 설정 화면을 먼저 채우세요.")
config.apply()
data.load_all()
people = data.parse_people(Path(a.table).read_text(encoding="utf-8-sig"))
p = data.new_project(a.pid, a.name, people, a.src)
print(f"만들었어요: {p.dir}  인물 {len(people)}명 · 장면 {len(p.data['scenes'])}개 (장면·설정은 {a.src or '예시 작품'} 에서 복사)")
print("다음: 그림공방 → 인물 창 → 「전신 참고 만들기」로 기준 그림부터.")
