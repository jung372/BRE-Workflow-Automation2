# Codex 클라우드 개발 인수인계

## 현재 코드와 범위

이 브랜치에는 풍력대동여지도의 검토 목록, 비공개 추적 내보내기, 허가 변경 이력과 기한, 지역 집계, 사업지 주소, 발행 검증, 백업 보관 도구와 합성 테스트가 있다. 개발 환경에서는 백업·복구 시나리오도 임시 디렉터리에서 검증한다.

2026-11-29 KST 검토 목록 기준으로 원본 864쪽의 이미지를 대조했다. 전 행 검토를 마친 726쪽(84.0%)을 승인했으며, 138쪽과 재검토 행 175건이 남아 있다. 동일 허가인지 검토가 필요한 반복 번호는 405그룹이다. 다음 묶음은 비공개 검토 목록의 최신 집계에서 시작한다. 사업·허가 매칭률은 매칭 대상과 근거로 연결한 건수를 함께 집계한다. 페이지 승인율은 별도로 기록한다.

발행 차단 4건은 미승인 페이지, 미분류 원행, 서명된 정답 표본·원행 대사 미충족, 수집 범위 미확인이다.

발전사업허가(EBL)를 시도했거나 취득한 육상풍력은 정보가 빠지거나 상충해도 개별 추적 대상으로 보존한다. 확인되지 않은 유형·사업 동일성·반복 번호는 검토 대기로 유지한다. 해상풍력은 조사 범위에서 제외한다. 환경영향평가는 신청·접수 및 협의 완료 여부만 확인하고, 정보공개포털(`open.go.kr`)과 관할 기관의 공식 자료에서 개발행위허가 신청 여부와 사용전검사 여부를 우선 확인한다.

## 안전한 개발 환경

Codex에서 **Cloud**와 `BRE-Workflow-Automation2` 환경을 선택한다. 연결 저장소는 `jung372/BRE-Workflow-Automation2`, 작업 기준 브랜치는 `codex/wind-map-cloud-handoff`다. 브랜치 선택기가 없으면 첫 지시에 아래 작업 예시를 붙여 넣는다. 해당 브랜치로 전환하면 `bash scripts/codex_cloud_setup.sh`를 사용할 수 있다. 의존성 설치에는 PyPI와 `files.pythonhosted.org` 접근이 필요하다. [Codex Cloud 환경 가이드](https://learn.chatgpt.com/docs/environments/cloud-environments)

저장소 루트에서 다음 명령으로 의존성을 설치하고 오프라인 검증을 실행한다.

```bash
bash scripts/codex_cloud_setup.sh
.venv-cloud/bin/python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/test_wind_news_frontend.js tests/test_solar_news_frontend.js tests/test_wind_map_frontend.js
```

Python 3.11 이상과 Node.js가 필요하다. 설치 스크립트는 기존 requirements 파일을 사용해 `.venv-cloud`에 설치하고 의존성 충돌을 검사한다. PDF 이미지 대조에는 Poppler 등 별도의 렌더러가 필요하다.

운영 DB·원본·검토 배치·백업은 Git 저장소 밖의 비공개 런타임에 있다. 클라우드 체크아웃에는 자동으로 포함되지 않으므로 저장소만으로 실제 원문 검토를 재개할 수 없다. 사용자가 승인한 안전한 경로로 필요한 자료와 일관 백업을 제공받기 전에는 합성 fixture로 코드만 검증한다. 비공개 자료, 계정 정보, DB, 검토 기록을 공개 저장소나 테스트 fixture에 넣지 않는다.

실자료를 사용할 수 있게 되면 검증된 일관 백업을 격리 경로에 복원한다. 먼저 `operator/progress.json`과 `operator/review-worklist.json`, 작업 중인 묶음, 원본 해시와 렌더링 이미지를 확인한다. `wind_map/README.md`의 절차에 따라 문서·행 근거와 감사 기록을 보존한다. 페이지 승인, 행 분류, 허가·사업 연결, 지역·변경 이력을 각각 검산하고 발행 차단 조건을 확인한다.

## 운영 경계

이 저장소의 `main` 및 `feature/**` 푸시는 서버 배포 워크플로를 시작할 수 있다. 코드 리뷰는 `codex/` 브랜치에서 진행하고, 운영 반영은 별도 승인 범위를 확인한다. 원격 push, 웹 데이터 발행, Teams 전송, 정보공개청구 제출은 각각 사용자가 승인한 범위에서만 수행한다. `run_local.py --no-push`도 로컬 쓰기와 수집을 수행하므로 읽기 전용 검사로 취급하지 않는다.

클라우드에서 이어갈 작업 예시:

> `jung372/BRE-Workflow-Automation2`의 `codex/wind-map-cloud-handoff`에서 시작해 주세요. `AGENTS.md`, `PROJECT_GUIDE.md`, `docs/CODEX-CLOUD-HANDOFF.md`, `wind_map/README.md`를 읽고 `bash scripts/codex_cloud_setup.sh`와 문서의 오프라인 테스트를 실행해 주세요. 육상풍력 EBL 신청·취득 사업을 추적하고 개발행위허가 신청·사용전검사 근거를 연결하는 작업을 이어가 주세요. 비공개 자료가 제공된 경우 검증된 복원본을 사용하고, 자료가 없으면 합성 데이터로 코드와 테스트를 개선해 주세요. 발전사업 매칭의 분모, 근거 확인 건수, 미확정 건수를 보고하고 발행 차단 조건을 지켜 주세요.
