# 풍력대동여지도 Codex Cloud 인계

## 시작 위치

Codex에서 **Work in → Cloud → BRE-Workflow-Automation2**를 선택한다. 이 환경은 저장소 `jung372/BRE-Workflow-Automation2`를 `main`으로 체크아웃한다. 첫 요청에 [`codex/wind-map-cloud-handoff`](https://github.com/jung372/BRE-Workflow-Automation2/tree/codex/wind-map-cloud-handoff) 브랜치를 명시하고, 아래 명령으로 최신 `HEAD`를 확인한 뒤 설치와 검증을 실행한다. 인계 브랜치로 설정한 전용 환경에서는 Install script에 `bash scripts/codex_cloud_setup.sh`를 지정할 수 있다. [OpenAI Codex Cloud 환경 안내](https://learn.chatgpt.com/docs/environments/cloud-environments)

환경이 기본 브랜치로 시작한 경우, 저장소 루트의 깨끗한 체크아웃에서 인계 브랜치를 가져온다. 새 체크아웃과 기존 인계 브랜치 모두에서 같은 명령을 쓸 수 있다. 로컬 커밋과 원격 이력이 갈라져 있으면 fast-forward 단계에서 멈추고 차이를 확인한다.

~~~bash
handoff_branch=codex/wind-map-cloud-handoff
git fetch origin "refs/heads/$handoff_branch:refs/remotes/origin/$handoff_branch" && (
  if git show-ref --verify --quiet "refs/heads/$handoff_branch"; then
    git switch "$handoff_branch"
  else
    git switch --create "$handoff_branch" --no-track "origin/$handoff_branch"
  fi && git merge --ff-only "origin/$handoff_branch" && git rev-parse --short HEAD
)
~~~

~~~bash
bash scripts/codex_cloud_setup.sh
bash scripts/codex_cloud_setup.sh --verify
~~~

설치는 Python 3.11 이상과 venv 모듈을 사용하고, 검증에는 Node.js도 필요하다. Ubuntu 시스템 Python에 venv가 빠져 있으면 해당 Python 버전에 맞는 `python3-venv` 패키지를 설치한다. 첫 명령은 루트·뉴스·풍력대동여지도의 요구사항을 `.venv-cloud`에 설치한다. 두 번째 명령은 `pip check`, CLI 진입점, 풍력 Python 회귀와 풍력·뉴스 프런트엔드 테스트를 실행한다. 풍력 회귀는 합성 운영본을 백업·복원한 다음 실제 CLI로 검토 목록과 추적 자료를 생성하고, 원본 해시·미승인 페이지·발행 차단 상태를 대조한다.

Ubuntu 24.04의 Python 3.12.3과 Node.js 24.18.0으로 의존성 설치, 풍력 Python 112개와 프런트엔드 37개를 확인한 기록이 있다. Windows에서도 풍력 Python 112개를 통과했다. 첫 Cloud 작업에서 최신 커밋으로 같은 검증 명령을 실행하고 커밋 SHA와 결과를 기록한다.

저장소 전체 회귀는 `python -m unittest discover -s tests -p 'test_*.py' -v`로 실행한다. Windows 서버용 검사는 실행 호스트에 따라 결과가 달라질 수 있으므로 환경과 결과를 함께 기록한다.

```bash
source .venv-cloud/bin/activate
review_runtime="$(mktemp -d)"
python -m wind_map --runtime "$review_runtime" init
python -m wind_map --runtime "$review_runtime" status
python -m wind_map --runtime "$review_runtime" review-worklist "$review_runtime/worklist.json"
```

## 이어서 개발할 범위

인계 브랜치에는 검토 목록, 비공개 사업 추적 내보내기, 기한·사업지 주소의 이력 처리, 지역·중복 용량 검증, 백업 보관, 합성 회귀 테스트가 있다. 대장 전쪽을 육안으로 확인했으며, 일부 쪽은 모든 행의 유형 또는 이어쓰기를 확정할 근거가 더 필요하다. 반복 대장번호와 사업자·부지 등 원문 근거가 일치하는 행은 사업 또는 잠정 허가에 연결했다. 연결과 법적 허가 동일성 확정은 각각 검증한다. 미승인 쪽과 미연결 행부터 재개하고, 지역 합계와 변경 이력은 실제 검토 자료가 있는 환경에서 검산한다.

2026-11-30 검토에서는 최초 허가, 사업자 승계, 합병과 반납 표기를 후속 변경 및 공개 근거와 대조해 추적 연결을 보강했다. 실증단지의 대장 원문 이미지, 발전사업허가 변경 심의, 공유수면 점용·사용허가, 운영 설비 목록을 대조했다. 심의에 기재된 설비와 실제 운영이 확인된 설비를 각각 관측으로 남겼으며, 개별 호기와 허가의 대응 및 전체 부지 범위는 추가 근거를 기다린다. 날짜별 이력·지역 집계와 원본 해시를 일관 백업에서 대조했고 기존 승인·사업·이력과 발행 차단을 확인했다.

다음 검토는 인계 시점의 미연결 후보와 미분류 행부터 이어간다. 특히 육상·해상 범위가 불명확한 사업, 설비와 용량이 서로 다른 출처, 이어쓰기의 발전원 표기를 원문에서 대조한다. 연결된 관측에는 임시 사업·허가 연결이 포함되므로 법적 허가 동일성, 반복 번호, 권역별 집계 및 발행 검증은 각 근거가 확보될 때까지 검토 대상으로 남긴다.

- `review-worklist`로 페이지별 검토, 후보 행, 반복 번호 및 발행 차단을 점검한다. `export-tracking`은 확인된 육상 사업과 유형 미확정 관측, 신청·허가·검사 근거를 런타임의 비공개 JSON과 HTML로 내보낸다.
- 대장의 원문과 날짜 정밀도, 사업준비기간과 공사계획인가 기한을 보존한다. 사업지 주소는 적용일, 근거, 전체·일부 범위와 함께 관리한다. 지역 합계와 중복 용량 검증은 발행 전에 수행한다.
- 발전사업허가(EBL)를 신청했거나 취득한 육상 프로젝트를 개별 추적한다. 자료 누락과 상충이 있어도 관측을 남기고, 동일 사업이나 반복 번호를 근거 없이 확정하지 않는다. 해상풍력은 검토 범위에서 제외한다.
- 개발행위허가 신청·처분과 사용전검사를 우선한다. 정보공개포털에서 일치하는 문서를 확인하고, 목록이 점검 중이거나 근거가 부족하면 관할 기관의 공식 고시·공고나 검사기관 자료로 보완한다. 환경영향평가는 신청·접수와 협의 완료 여부까지만 확인한다. 검색 미발견은 미확인 상태로 둔다.
- 원본 전체 검토, 행과 허가의 대사, 권역별 집계, 변경 이력 검산 및 발행 차단의 완료 조건은 [풍력대동여지도 운영 가이드](../wind_map/README.md)에서 확인한다.

## 운영 자료와 배포

실제 운영 DB, 원본, 백업, 감사 기록과 진행 수치는 로컬 비공개 런타임에 있다. Cloud 체크아웃은 합성 자료로 개발과 검증을 시작한다. 실자료 검토는 승인된 비공개 경로로 받은 최신 일관 백업과 같은 시점의 `operator/progress.json`, `operator/review-worklist.json`, 작업 묶음 기록에서 재개한다. 실자료는 공개 저장소와 작업의 Git 체크아웃 밖에서 다룬다.

1. 작업 잠금과 진행 중인 묶음을 확인한다. `operator/progress.json`의 `last_completed_batch`가 가리키는 묶음에서 `backup-after/`와 `final-operator-audit.json`을 확인하고, 같은 점검의 `operator/review-worklist.json`과 수치 및 기준 시점을 대조한다. 운영 DB가 처리 중이라면 마지막 검증 백업을 사용한다. 감사 기록에는 남은 발행 차단과 기존 승인·사업·이력의 보존 확인이 포함된다.
2. 자료 전달에는 일관 백업 한 벌과 그 백업과 일치하는 진행·감사 기록을 사용한다. 아래 `bundle`에 `backup-after/`, `received_worklist`에 함께 전달받은 `review-worklist.json`, `private_review_runtime`에 새 비공개 복원 경로를 지정한다. 복원 명령은 파일 해시와 DB가 참조하는 원본 목록을 확인한다. Windows에서 저장한 원본 경로도 Linux에서 읽을 수 있다.
3. 복원본에서 검토 목록을 다시 만들고 인계 목록과 대조한다. 생성 시각을 제외한 페이지, 행, 반복 번호와 원본 검사 결과를 비교한다. `status`의 발행 차단도 해당 묶음의 감사 기록과 대조한다. 차이가 있으면 검토를 시작하기 전에 코드와 자료의 기준 시점 및 작업 묶음을 확인한다.
4. 확인한 원문 이미지, 해시, 행 분류와 연결 근거를 복원본의 비공개 작업 기록에 남긴다. 보고에는 이미지 확인 범위, 전행 분류 승인 범위, 연결된 후보와 실제 허가 동일성 확인 여부, 미분류 행, 남은 발행 차단을 각각 적는다. 운영 DB에 적용할 때는 별도 검산과 감사 기록을 남긴다.

기존 백업을 옮길 때는 `complete.json`, SQLite, 문서 해시와 대응하는 `originals/`를 같은 묶음으로 사용한다. 시험용 복원 사본에 중복 원본 정리 기록이 있으면 운영 묶음의 완전한 `backup-after/`를 사용한다.

운영 적용과 백업이 끝난 뒤 진행 기록의 저장에 실패할 수 있다. 이 경우 기존 작업 묶음의 적용·격리 검증 파일과 백업을 먼저 찾는다. 적용을 다시 실행하기 전에 운영 DB를 읽기 전용으로 열어 백업과 감사 로그를 대조한다. 일치하면 누락된 감사 파일과 진행 기록을 마감하고, 다르면 마지막으로 일치가 확인된 백업의 상태에서 원인을 조사한다.

~~~bash
python -m wind_map restore-bundle "$bundle" "$private_review_runtime" &&
  python -m wind_map --runtime "$private_review_runtime" status &&
  python -m wind_map --runtime "$private_review_runtime" review-worklist "$private_review_runtime/handoff-review-worklist.json" &&
  python - "$received_worklist" "$private_review_runtime/handoff-review-worklist.json" <<'PY'
import json
import sys
from pathlib import Path

expected, actual = [json.loads(Path(path).read_text(encoding="utf-8-sig")) for path in sys.argv[1:]]
for worklist in (expected, actual):
    worklist.pop("generated_at", None)
if expected != actual:
    missing = object()
    sections = sorted(key for key in expected.keys() | actual.keys() if expected.get(key, missing) != actual.get(key, missing))
    raise SystemExit("Review worklists differ in: " + ", ".join(sections))
print("Review worklists match.")
PY
~~~

`main`과 `feature/**` 푸시는 서버 배포를 시작할 수 있다. 후속 개발은 `codex/` 브랜치에서 진행한다. 운영 반영, 웹 데이터 발행, Teams 전송 및 정보공개청구 제출은 승인된 작업 범위에서만 실행한다. `run_local.py --no-push`는 데이터 수집과 로컬 쓰기를 수행한다.

## Cloud에 보낼 첫 요청

> `jung372/BRE-Workflow-Automation2`의 `codex/wind-map-cloud-handoff` 최신 커밋에서 시작해 주세요. `main`으로 열렸으면 인계 브랜치를 fetch한 뒤 전환해 주세요. AGENTS.md, PROJECT_GUIDE.md, docs/CODEX-CLOUD-HANDOFF.md, wind_map/README.md를 읽고 설치 및 오프라인 테스트를 실행해 주세요. 육상풍력의 발전사업허가 신청·취득 프로젝트를 개별 추적하고, 개발행위허가와 사용전검사 근거를 우선해 주세요. 미확정 관측과 발행 검증 기준을 보존하고, 실제 검토는 승인된 비공개 런타임을 제공받은 경우에 이어가 주세요.
