# Codex 클라우드 개발 인수인계

## 현재 코드와 범위

이 브랜치에는 풍력대동여지도의 검토 목록, 비공개 추적 내보내기, 허가 변경 이력과 기한, 지역 집계, 사업지 주소, 발행 검증, 백업 보관 도구와 합성 테스트가 있다. 개발 환경에서는 백업·복구 시나리오도 임시 디렉터리에서 검증한다.

2026-11-30 01:38 KST 운영 검산 기준이다. 원본 이미지 864쪽을 대조했고, 전 행 검토를 마친 830쪽(96.1%)을 승인했다. 미승인 34쪽과 재검토 41행이 남았다.

| 지표 | 확인 결과 |
| --- | --- |
| 대장 후보 행의 사업·허가 연결 근거 | 1,619행 중 1,102행(68.1%). 연결 근거 미확인 517행 |
| 연결 지표의 범위 | 후보 **행**을 센다. 실제 허가증을 대조한 행과 대장·공식 자료를 근거로 사업 또는 잠정 허가에 연결한 행을 포함한다. |
| 최신 운영 검증 | 원본 해시 427건, SQLite 무결성, 일관 백업의 423파일 해시, 지역 집계·허가 이력 112개 기준일 확인 |
| 발행 차단 8건 | 미승인 페이지, 미분류 원행, 서명된 정답 표본·원행 대사 미충족, 수집 범위 미확인, 용량 중복 미해결 4건 |

마지막 묶음에서는 대장과 공식 전력수급기본계획을 대조해 육상풍력 4개 사업에 이력 관측 21행과 주소 이어쓰기 3행을 연결했다. 이 묶음의 실제 허가증 번호와 취소 효력은 추가 근거를 기다린다. 보류 이력은 지역 용량 합계에서 제외했다. 근거·판정·복원 위치는 비공개 런타임의 `operator/progress.json`에서 찾을 수 있다.

다음 묶음은 `operator/review-worklist.json`과 최신 연결 대사 기록에서 시작한다. 미승인 페이지 및 재검토 행과 연결 근거 미확인 후보를 각각 추적한다. 매칭률을 보고할 때는 분모, 근거로 연결한 행, 확인된 실제 허가증과 미확정 건수를 명시한다. 고유 사업 수와 페이지 승인율은 각각 집계한다. 사업명·소재지·용량이 유사한 행은 원문과 변경 이력을 확인할 때까지 독립 관측으로 보존한다.

발전사업허가(EBL)를 시도했거나 취득한 육상풍력은 정보가 빠지거나 상충해도 개별 추적 대상으로 보존한다. 확인되지 않은 유형·사업 동일성·반복 번호는 검토 대기로 유지한다. 해상풍력은 조사 범위에서 제외한다. 환경영향평가는 신청·접수 및 협의 완료 여부만 확인하고, 정보공개포털(`open.go.kr`)과 관할 기관의 공식 자료에서 개발행위허가 신청 여부와 사용전검사 여부를 우선 확인한다. 포털 정보목록·원문 메뉴의 점검이 끝났는지 확인하고, 점검 중에는 관할 기관의 공식 공개 자료를 조회한다.

## 안전한 개발 환경

Codex의 **Work in → Cloud**에서 실행 가능한 `BRE-Workflow-Automation2` 환경을 선택한다. 저장소는 `jung372/BRE-Workflow-Automation2`이고 개발 기준은 `codex/wind-map-cloud-handoff` 브랜치다. 새 작업에서 브랜치를 선택할 수 있으면 이 브랜치로 시작한다. 저장된 환경의 기본 체크아웃은 `main`이다. `main`으로 시작한 새 작업에서는 저장소 루트의 깨끗한 체크아웃에서 아래 명령을 실행한다. [OpenAI Docs의 Codex Cloud 환경 가이드](https://learn.chatgpt.com/docs/environments/cloud-environments)

```bash
git fetch origin refs/heads/codex/wind-map-cloud-handoff:refs/remotes/origin/codex/wind-map-cloud-handoff
git switch codex/wind-map-cloud-handoff
git merge --ff-only origin/codex/wind-map-cloud-handoff
git rev-parse --short HEAD
```

저장소 루트에서 다음 명령으로 의존성을 설치하고 오프라인 검증을 실행한다. 환경의 수동 설정 스크립트를 사용한다면 이 브랜치에서 `bash scripts/codex_cloud_setup.sh`를 실행하도록 지정한다. 환경이 `main`을 체크아웃하도록 설정되어 있으면 브랜치를 전환한 뒤 같은 명령을 실행한다.

```bash
bash scripts/codex_cloud_setup.sh
.venv-cloud/bin/python -m wind_map --help
.venv-cloud/bin/python -m unittest discover -s tests -p 'test_wind_map*.py' -v
node --test tests/test_wind_news_frontend.js tests/test_solar_news_frontend.js tests/test_wind_map_frontend.js
```

저장소 전체 오프라인 회귀는 같은 Python으로 `-p 'test_*.py'`를 실행한다. 운영 Windows 전용 검사는 Linux에서 실행할 수 있는 범위를 테스트가 판단한다.

Python 3.11 이상과 `venv`, Git, Node.js가 필요하다. Ubuntu·Debian에서 `ensurepip`가 없으면 환경 준비 단계에서 Python 버전에 맞는 `python3-venv` 패키지를 설치한다. Git은 발행 경합을 모의하는 로컬 테스트에도 사용한다. 설치 스크립트는 기존 requirements 파일을 사용해 `.venv-cloud`에 설치하고 의존성 충돌을 검사한다. 최초 설치에는 PyPI와 `files.pythonhosted.org` 접근이 필요하다. PDF 페이지 이미지는 설치된 `pypdfium2` 또는 Poppler로 렌더링해 대조한다.

운영 DB·원본·검토 배치·백업은 Git 저장소 밖의 비공개 런타임에 있다. 클라우드 체크아웃에는 자동으로 포함되지 않으므로 저장소만으로 실제 원문 검토를 재개할 수 없다. 사용자가 승인한 안전한 경로로 필요한 자료와 일관 백업을 제공받기 전에는 합성 fixture로 코드만 검증한다. 비공개 자료, 계정 정보, DB, 검토 기록을 공개 저장소나 테스트 fixture에 넣지 않는다.

실자료 검토를 재개할 때는 검증된 최신 일관 백업 1개와 같은 시점의 `operator/progress.json`, `operator/review-worklist.json`, 이어서 검토할 묶음의 증빙을 함께 확인한다. DB와 참조 원본은 `restore-bundle`로 새 비공개 경로에 복원한다. 묶음이 진행 중인지 확인해 DB 반영을 한 작업에서만 수행한다. 원본 해시와 페이지 렌더링 이미지를 대조하고 `wind_map/README.md`의 절차에 따라 행 근거와 감사 기록을 보존한다. 페이지 승인, 행 분류, 허가·사업 연결, 지역·변경 이력을 각각 검산하고 발행 차단 조건을 확인한다.

## 운영 경계

이 저장소의 `main` 및 `feature/**` 푸시는 서버 배포 워크플로를 시작할 수 있다. 코드 리뷰는 `codex/` 브랜치에서 진행하고, 운영 반영은 별도 승인 범위를 확인한다. 원격 push, 웹 데이터 발행, Teams 전송, 정보공개청구 제출은 각각 사용자가 승인한 범위에서만 수행한다. `run_local.py --no-push`는 로컬 쓰기와 수집을 수행한다.

### 클라우드 작업 요청 예시

> `BRE-Workflow-Automation2` 클라우드 환경에서 `jung372/BRE-Workflow-Automation2`의 `codex/wind-map-cloud-handoff` 브랜치로 시작해 주세요. `AGENTS.md`, `PROJECT_GUIDE.md`, `docs/CODEX-CLOUD-HANDOFF.md`, `wind_map/README.md`를 읽고 설치 스크립트와 오프라인 테스트를 실행해 주세요. 육상풍력 EBL 신청·취득 사업을 추적하고 개발행위허가 신청·사용전검사 근거를 연결하는 작업을 이어가 주세요. 비공개 자료가 제공된 경우 검증된 복원본을 사용하고, 자료가 없으면 합성 데이터로 코드와 테스트를 개선해 주세요. 발전사업 매칭의 분모, 근거 확인 건수, 미확정 건수를 보고하고 발행 차단 조건을 지켜 주세요.
