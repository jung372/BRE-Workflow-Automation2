# Codex 클라우드 개발 인수인계

## 현재 코드와 범위

이 브랜치에는 풍력대동여지도의 검토 목록, 비공개 추적 내보내기, 허가 변경 이력과 기한, 지역 집계, 사업지 주소, 발행 검증, 백업 보관 도구와 합성 테스트가 있다. 개발 환경에서는 백업·복구 시나리오도 임시 디렉터리에서 검증한다.

2026-11-30 00:19 KST 운영 검산 기준으로 원본 이미지 864쪽을 대조했고, 전 행 검토를 마친 830쪽(96.1%)을 승인했다. 미승인 34쪽과 재검토 41행이 남았다. 검토 목록에는 반복 번호 405그룹이 표시된다. 이 집계는 대장 번호의 반복을 센 것이므로 이미 확인한 연결과 추가 검토가 필요한 연결을 구분하려면 그룹별 감사 기록을 확인한다.

최근 묶음은 공식 원문으로 허가번호 2건을 확인하고 기존 대장 11행과 대조했다. 출처 해시 423건, SQLite 무결성, 일관 백업 419개 파일을 검증했고 변경 이력과 지역 집계를 12개 기준일에서 대조했다. 자료별 판정과 백업 위치는 비공개 런타임의 `operator/progress.json`에 기록돼 있다. 이 수치는 페이지 검토와 출처 검증의 진척을 나타낸다.

다음 묶음은 비공개 검토 목록의 최신 집계에서 시작한다. 사업·허가 매칭률을 보고할 때는 매칭 대상의 범위와 분모, 근거로 연결한 건수, 미확정 건수를 함께 밝힌다. 페이지 승인율은 별도로 집계한다. 사업명·소재지·용량이 유사한 행도 원문과 변경 이력을 확인하기 전까지 독립 관측으로 보존한다.

발행 차단 7건이 남아 있다. 미승인 페이지, 미분류 원행, 서명된 정답 표본·원행 대사 미충족, 수집 범위 미확인과 용량 중복 미해결 3건이다.

발전사업허가(EBL)를 시도했거나 취득한 육상풍력은 정보가 빠지거나 상충해도 개별 추적 대상으로 보존한다. 확인되지 않은 유형·사업 동일성·반복 번호는 검토 대기로 유지한다. 해상풍력은 조사 범위에서 제외한다. 환경영향평가는 신청·접수 및 협의 완료 여부만 확인하고, 정보공개포털(`open.go.kr`)과 관할 기관의 공식 자료에서 개발행위허가 신청 여부와 사용전검사 여부를 우선 확인한다.

## 안전한 개발 환경

Codex의 **Work in → Cloud**에서 `BRE-Workflow-Automation2` 환경을 선택한다. 저장소는 `jung372/BRE-Workflow-Automation2`이고 개발 기준은 `codex/wind-map-cloud-handoff` 브랜치다. 저장된 환경이 `main`을 가져오므로, 채팅을 시작할 때 브랜치 선택 항목이 있으면 인수인계 브랜치를 지정한다. `main`으로 시작하면 깨끗한 개발 체크아웃에서 아래 명령을 실행한다. [Codex Cloud 환경 가이드](https://learn.chatgpt.com/docs/environments/cloud-environments)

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
