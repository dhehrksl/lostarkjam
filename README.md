# 로스트아크 데이터 분석 플랫폼 (loark-analytics)

> 공식 OpenAPI로 거래소 시세를 **시계열로 수집·저장**하고, 추세 분석과 시세 예측의 기반을 제공하는 백엔드 서비스.

## 동기 (왜 만들었나)

로스트아크를 하면서 기존 전적/시세 사이트들은 **"지금 시세가 얼마다"** 라는 현재 스냅샷까지만 보여줬다.
정작 궁금한 **"이 재료 가격이 오를까 내릴까", "내가 시간 대비 골드를 잘 벌고 있나"** 는 아무도 알려주지 않았다.
그래서 시세를 **매일 쌓아 추세를 분석하고 예측까지** 하는 서비스를 직접 만들기로 했다.

## 아키텍처

```
로스트아크 OpenAPI ──(httpx, 인증·레이트리밋 처리)──▶ 수집기(Collector)
                                                          │
                                          APScheduler(N분마다 실행)
                                                          ▼
                                              PostgreSQL (시계열 스냅샷)
                                                          │
                                                   FastAPI (조회·통계 API)
                                                          ▼
                                  [모듈 A] 시세 예측  [모듈 B] 골드 효율  [모듈 C] 메타 통계
```

현재 구현: **공통 백본(0단계)** — 수집 파이프라인 + 저장 + 조회 API.
다음 단계: 모듈 A(시세 예측 모델을 FastAPI로 서빙).

## 기술 스택과 선택 이유

| 기술 | 왜 이걸 선택했나 (면접 대비) |
|------|------------------------------|
| **FastAPI** | 비동기 I/O가 외부 API 다건 호출에 유리. 자동 OpenAPI 문서(`/docs`)로 시연이 쉬움. |
| **PostgreSQL** | 시계열 누적 + 집계 쿼리에 강하고, 윈도우 함수로 추세 분석에 유리. |
| **SQLAlchemy 2.0 (async)** | 타입 힌트 기반 모델, asyncpg와 결합해 비동기 일관성 유지. |
| **APScheduler** | 별도 인프라 없이 앱 내장으로 주기 수집. (규모 커지면 Celery로 분리 예정) |

## 빠른 시작

```bash
# 1) 가상환경 + 의존성
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt

# 2) 환경변수 설정
copy .env.example .env        # Windows
#  .env 를 열어 LOSTARK_API_KEY 에 발급받은 토큰을 넣는다.
#  토큰 발급: https://developer-lostark.game.onstove.com
#  DB는 기본값(SQLite)이라 따로 설치할 게 없다.

# 3) 서버 실행
uvicorn app.main:app --reload

# 4) 확인
#  http://localhost:8000/       ← 대시보드(차트 + 예측 화면)
#  http://localhost:8000/docs   ← Swagger UI (개발자용 API 문서)
#  POST /collect/run 으로 즉시 한 번 수집 → 대시보드에서 아이템 선택
```

### 화면(대시보드)

`http://localhost:8000/` 로 접속하면 브라우저에서 바로 볼 수 있다:
- 아이템 선택 → **시세 시계열 차트**(최저가) + **예측선**(점선)
- **예측 패널**: 다음 시세, 오를까/내릴까, 변화율, 백테스트 MAE
- 모델 선택(선형추세 / 이동평균 / 직전값) 즉시 비교

백엔드 + scikit-learn 예측이 본체이고, 화면은 이를 시연하는 가벼운 정적 UI(HTML + Chart.js)다.

### 시세 예측 바로 보기 (데이터 쌓이기 전 데모)

실데이터가 며칠 쌓이기 전이라면, 합성 데이터로 예측 API를 시연할 수 있다.

```bash
python -m scripts.seed_demo            # '[데모] ...' 아이템 시계열 생성
# 서버 실행 후:
#  GET /api/predict/[데모] 운명의 파괴석?model=linear_trend
#  → 다음 시세 예측 + 추세(up/down) + 백테스트 MAE
```

## 모듈 A: 시세 예측 설계 (면접 포인트)

- **단순 모델부터**: `naive`(직전값) → `moving_average` → `linear_trend`(선형회귀).
  데이터가 적을 때 무거운 딥러닝을 쓰지 않는 "정직한 모델 선택".
- **교체 가능한 구조**: 세 모델이 같은 `BasePredictor` 인터페이스. 데이터가 쌓이면 모델만 갈아끼우면 된다.
- **정직한 평가**: `walk-forward 백테스트`로 MAE 측정 — 미래를 안 보고 과거로만 학습해 다음 점을 맞춘다.
- **해석 제공**: 선형회귀의 기울기로 "오를까/내릴까"를 설명. 결과만이 아니라 *왜* 그런지 말할 수 있다.

> **PostgreSQL로 돌리고 싶다면 (선택):** Docker가 있으면 `docker compose up -d` 로 DB를 띄우고,
> `.env` 의 `DATABASE_URL` 을 PostgreSQL 줄로 바꾸면 된다. 로컬 개발은 SQLite로 충분하다.

## 로드맵

- [x] **0단계 백본**: OpenAPI 연동 · 스케줄 수집 · PostgreSQL 저장 · 조회 API
- [x] **모듈 A**: 시세 시계열 예측 → FastAPI 서빙 (`/api/predict/{item}`). naive·이동평균·선형추세 3모델을 공통 인터페이스로 교체 가능, walk-forward 백테스트 MAE 제공
- [x] **아크그리드 최적화 (플래그십)**: 보유 젬을 6개 코어에 최적 배치하는 정수 제약 최적화. OR-Tools CP-SAT 모델(의지력 용량·슬롯·계열·코어포인트→단계보상 reification 제약). `POST /api/arkgrid/optimize`. 브루트포스 대조로 최적성 검증, `proved_optimal` 플래그로 증명 여부 노출. 게임 상수는 프리셋/입력 데이터로 받아 패치에 견고.
  - [x] **실제 게임 젬 모델**: 추상 `value` 대신 의지력·질서/혼돈 포인트(1~5)·부가 전투옵션(공격력/추가피해/보스피해, 레벨1~5) 구조. `combat_value` 환산으로 전투가치 파생. 구버전 `value`는 폴백 호환.
  - [x] **3모드 최적화**(aloa.gg 벤치마크): `point_first`(포인트 우선)·`balanced`(균형)·`stat_first`(스탯 우선). 사전식(big-M lexicographic)으로 1·2순위 분리. `goal_point`(코어별 목표 포인트)와 `require_goals` 강제 + INFEASIBLE 사유 보고.
  - [x] 분석 기능 4종: ①현재 vs 최적 비교 ②3모드 동시 비교 ③Top-N 차선책(no-good cut) ④젬 교체추천(민감도) — 모두 스레드풀 오프로딩으로 이벤트 루프 비차단.
  - [x] **실사용 UI**(`/ui/arkgrid.html`): 젬 빌더(전투옵션 슬롯), 6코어 포인트 진행바(임계 눈금 10/14/17/18/19/20 + 목표선), 모드 선택, 추정치 태그, 공유링크(URL 해시)·자동 저장.
  - [x] pytest 스위트(`tests/arkgrid/`): 제약 정합성·모드 우선순위·목표 강제·브루트포스 최적성 교차검증·엣지케이스 14종.
  - [ ] 실제 배포 (순수 계산이라 stateless → 호스팅 쉬움)
  - [ ] 단계 보상(reward)·전투옵션 환산표 실측 수치로 교체 *(현재 추정값, `IS_ESTIMATE` 태그)*
- [ ] **모듈 B**: 레이드별 골드 효율 / 더보기 회수율 분석 API
- [ ] **모듈 C**: 상위 랭커 대량 수집 → 직업별 메타 분포 통계
- [ ] Docker 멀티스테이지 빌드 · CI(GitHub Actions) — *(우대사항, 백본 완성 후)*

## 프로젝트 구조

```
app/
  config.py          # pydantic-settings 설정
  database.py        # async 엔진/세션
  models.py          # 시계열 시세 테이블
  schemas.py         # API 응답 스키마 (DB와 분리)
  lostark/client.py  # OpenAPI 클라이언트 (인증·429 백오프 재시도)
  collectors/market.py  # 시세 수집기
  scheduler.py       # APScheduler 주기 실행
  ml/predictor.py    # 예측 모델 3종 (교체 가능한 공통 인터페이스)
  ml/service.py      # 시계열 로드 → 학습 → 예측 → walk-forward 백테스트
  arkgrid/models.py  # 아크그리드 도메인 모델 (젬 전투옵션·코어·3모드·목표포인트)
  arkgrid/solver.py  # CP-SAT 솔버: 포인트식/스탯식 분리, 3모드 사전식, 분석 4종
  arkgrid/presets.py # 게임 상수(등급별 의지력/단계/보상·전투옵션 환산표, IS_ESTIMATE)
  routers/           # /api/market, /api/predict, /api/arkgrid, /health
  static/arkgrid.html # 아크그리드 최적화 UI (젬 빌더 + 6코어 진행바 + 공유링크)
  static/index.html  # 시세 대시보드 (Chart.js)
  main.py            # FastAPI 앱 (lifespan + 정적 UI 서빙)
tests/arkgrid/       # 솔버 테스트(제약·모드·목표·브루트포스 대조·엣지케이스)
scripts/init_db.py   # 테이블 수동 생성
scripts/seed_demo.py # 데모용 합성 시세 시딩
scripts/demo_arkgrid.py          # 솔버 데모 + 브루트포스 최적성 검증
scripts/demo_arkgrid_features.py # 분석 기능 4종 데모
```
