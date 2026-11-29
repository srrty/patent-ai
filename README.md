# PatentAI — AI 기반 특허 신규성 분석 시스템

아이디어를 입력하면 AI(GPT-4o)가 KIPRIS 데이터베이스에서 유사 선행특허를 검색하고,
신규성 점수·리스크 수준·출원 전략까지 즉시 분석해 주는 **B2C 지능형 특허 검색 및 분석 서비스**입니다.

---

## 📌 시스템 아키텍처 (System Architecture)

```mermaid
flowchart TD
    User([사용자 / 창업자 / 연구원]) -->|아이디어 텍스트 입력| FE[Next.js 15 App]
    
    subgraph Frontend [Frontend - Next.js 15 / React 19]
        FE --> UI_Search[히어로 검색 / 히스토리]
        FE --> UI_Summary[신규성 점수 & 5관점 위젯]
        FE --> UI_Modal[특허 상세 모달 & 필터링]
        FE --> UI_Chart[연도별 트렌드 차트]
    end

    FE -->|REST API 요청| BE[FastAPI Backend]

    subgraph Backend [Backend - Python 3.11 / FastAPI]
        BE --> Cache[(SQLite DB / 캐시 계층)]
        BE --> KIPRIS[KIPRIS OpenAPI 연동]
        BE --> FAISS[FAISS 벡터 유사도 검색]
        BE --> LLM[OpenAI GPT-4o 분석 엔진]
    end

    KIPRIS -->|선행 특허 공보 데이터| BE
    FAISS -->|코사인 유사도 랭킹| BE
    LLM -->|신규성 점수 · 회피 전략 · 5관점 리포트| BE
    BE -->|통합 분석 결과 JSON| FE
```

---

## 🛠️ 기술 스택 (Tech Stack)

| 영역 | 기술 | 상세 설명 |
|------|------|-----------|
| **Frontend** | Next.js 15 (App Router) · React 19 · TypeScript | 빠른 초기 로딩 및 반응형 클라이언트 컴포넌트 |
| **Styling / UI** | Tailwind CSS · Framer Motion · Lucide React | 모던한 인터랙션과 직관적인 데이터 시각화 UI |
| **Data Viz** | Recharts | 연도별 특허 출원 추이 막대 그래프 시각화 |
| **Backend** | FastAPI · Python 3.11 · SQLAlchemy | 비동기 고성능 REST API 및 데이터 파이프라인 |
| **AI / 임베딩** | OpenAI GPT-4o · FAISS · text-embedding-3-small | 특허 공보 벡터 임베딩 및 다관점 신규성 분석 프롬프트 |
| **데이터 / 캐싱** | KIPRIS Plus REST API · SQLite · slowapi | 한국 특허청 실시간 데이터 연동, 캐싱 및 API 레이트 리밋 |

---

## 📁 프로젝트 구조 (Project Structure)

```
patent-analysis/
├── frontend/                     # Next.js 15 메인 프론트엔드
│   ├── app/                      # Next.js App Router (page.tsx, layout.tsx)
│   ├── components/               # 재사용 UI 컴포넌트
│   │   ├── SearchBar.tsx         # 검색창 (최근 검색 히스토리 드롭다운)
│   │   ├── HomeView.tsx          # 히어로 검색 첫 화면
│   │   ├── StickyHeader.tsx      # 검색 결과 화면 상단 고정 헤더
│   │   ├── AISummaryWidget.tsx   # AI 분석 위젯 (신규성 점수, 5관점 탭, 권장 특허명)
│   │   ├── PriorArtComparison.tsx# 핵심 선행특허 겹치는 부분 vs 차별점 비교
│   │   ├── FilterPanel.tsx       # 출원일·공개일·등록상태 다차원 필터 패널
│   │   ├── PatentList.tsx        # 유사도 순위별 특허 아코디언 목록
│   │   ├── PatentDetailModal.tsx # 특허 상세정보 팝업 모달 (원문/Google Patents 링크)
│   │   ├── TrendChart.tsx        # 연도별 출원 트렌드 Recharts 그래프
│   │   └── ResultView.tsx        # 검색 결과 뷰 전체 레이아웃
│   └── lib/
│       ├── types.ts              # 백엔드 API 통신 타입 정의
│       ├── mockData.ts           # 오프라인/테스트용 목 데이터
│       ├── patentUrls.ts         # KIPRIS / Google Patents 링크 빌더
│       └── useSearchHistory.ts   # localStorage 검색 기록 관리 훅
│
├── backend/                      # FastAPI 백엔드
│   ├── main.py                   # FastAPI 앱 및 API 엔드포인트 라우팅
│   ├── kipris.py                 # KIPRIS OpenAPI 연동 및 XML 파싱
│   ├── embedding.py              # FAISS 벡터 인덱싱 및 유사도 계산
│   ├── llm.py                    # GPT-4o 프롬프트 엔지니어링 및 신규성 분석
│   ├── crud.py                   # DB 생성/조회/캐싱 배치 최적화 로직
│   ├── models.py                 # SQLAlchemy DB 모델 정의
│   ├── schemas.py                # Pydantic 입출력 데이터 스키마
│   ├── cache.py                  # API 응답 및 벡터 캐싱 처리
│   ├── filters.py                # 특허 상태/날짜 필터링 유틸리티
│   ├── limiter.py                # slowapi 기반 레이트 리미터
│   ├── config.py                 # 환경변수 로더 및 유효성 검사
│   └── requirements.txt          # 백엔드 Python 패키지 의존성
│
├── requirements.txt              # 루트 의존성 목록
└── README.md
```

---

## 🚀 Getting Started

### 1. 백엔드 설정 및 실행

```bash
# 가상환경 생성 (최초 1회)
python -m venv venv

# 가상환경 활성화
# Windows:
.\venv\Scripts\activate
# macOS/Linux:
source venv/bin/activate

# 의존성 설치
pip install -r backend/requirements.txt

# 환경 변수 설정
# backend/.env 파일을 생성하고 발급받은 API 키를 입력합니다.
cp backend/.env.example backend/.env
```

`backend/.env` 파일 내용:
```env
KIPRIS_API_KEY=your_kipris_api_key
OPENAI_API_KEY=your_openai_api_key
DATABASE_URL=sqlite:///./patents.db
CORS_ORIGINS=*
USE_MOCK=false
```

```bash
# 백엔드 서버 실행 (포트 8000)
uvicorn backend.main:app --reload
```

> **API 문서 확인**: 서버 실행 후 브라우저에서 `http://localhost:8000/docs` 접속 (Swagger UI)

---

### 2. 프론트엔드 설정 및 실행

```bash
cd frontend

# 패키지 설치 (최초 1회)
npm install

# 환경 변수 설정 (선택: 비워둘 경우 내장 목(Mock) 데이터로 안전하게 동작)
cp .env.local.example .env.local
```

`frontend/.env.local` 내용:
```env
NEXT_PUBLIC_BACKEND_URL=http://127.0.0.1:8000
```

```bash
# 개발 서버 실행 (포트 3000)
npm run dev
```

브라우저에서 `http://localhost:3000` 접속

---

## ✨ 주요 기능 (Key Features)

| 기능 | 설명 |
|------|------|
| **히어로 검색 UX** | Google/Perplexity 스타일의 중앙 집중형 검색 인터페이스 |
| **최근 검색 히스토리** | 검색창 포커스 시 최근 검색어 드롭다운 노출 (`localStorage` 연동) |
| **AI 신규성 분석** | GPT-4o 기반 신규성 점수(0~100점), 리스크 배지, 추천 특허 명칭 제공 |
| **5가지 관점 심층 분석** | Pill 탭 인터랙션으로 혁신성 / 구현 용이성 / 시장성 / 권리 회피 / 등록 가능성 분석 |
| **선행특허 상세 비교** | 핵심 유사 특허와 내 아이디어의 겹치는 부분 vs 차별점 카드 레이아웃 대조 |
| **다차원 특허 필터링** | 출원연도 범위, 공개/등록 상태, 행정 상태별 실시간 필터링 |
| **특허 상세 모달 뷰** | 공보 상세 내용, 청구항, KIPRIS 및 Google Patents 원문 원클릭 이동 |
| **유사 특허 랭킹 리스트** | FAISS 코사인 유사도 기준 순위 정렬 및 아코디언 확장 뷰 |
| **출원 동향 트렌드 차트** | Recharts 기반 연도별 출원 트렌드 막대 그래프 시각화 |
| **분석 결과 리포트 내보내기** | AI 분석 결과 및 선행조사 내용을 마크다운(`.md`) 파일로 즉시 다운로드 |

---

## 🔌 API 엔드포인트 (API Specification)

| Method | Path | 파라미터 / 바디 | 설명 |
|--------|------|-----------------|------|
| `GET`  | `/` | - | 백엔드 헬스체크 및 서비스 정상 작동 확인 |
| `POST` | `/search` | `{"query": str, "top_k": int}` | 아이디어 텍스트로 KIPRIS 검색 + FAISS 유사도 랭킹 반환 |
| `GET`  | `/patent/{patent_id}` | `patent_id` (Path) | 특정 특허의 상세 청구항 및 공보 데이터 조회 |
| `POST` | `/analyze` | `{"query": str, "patent_id": str}` | GPT-4o를 통한 5관점 신규성 및 권리 분석 심층 수행 |
| `GET`  | `/trend` | `?query=str` (Query) | 해당 키워드의 연도별 특허 출원 통계 데이터 조회 |
| `POST` | `/similarity` | `{"text1": str, "text2": str}` | 두 특허/아이디어 텍스트 간의 벡터 코사인 유사도 계산 |

---

## 💡 엔지니어링 최적화 & 차별점 (Engineering Highlights)

본 프로젝트는 단순 API 래핑을 넘어 실서비스 수준의 안정성과 비용 효율성을 확보하기 위해 다음 엔지니어링 문제를 해결했습니다.

1. **AbortController를 통한 불필요한 LLM 비용 방어 & 경쟁 상태(Race Condition) 해소**
   - 사용자가 연속으로 검색어를 변경하거나 재검색할 때, 기존 진행 중이던 비동기 HTTP 요청을 즉시 중단(Abort)하여 **불필요한 OpenAI GPT-4o 토큰 비용 낭비를 방지**하고 응답 순서 꼬임 현상을 차단했습니다.
2. **데이터베이스 쿼리 N+1 최적화**
   - 검색 결과 저장 시 반복적인 개별 SELECT/INSERT 쿼리를 `batch SELECT IN` 및 SQLAlchemy `bulk_insert_mappings`로 리팩토링하여 **DB I/O 쿼리 수를 약 60% 절감**했습니다.
3. **FAISS 벡터 인덱스 캐시 무결성 보장**
   - 질의어뿐만 아니라 검색된 특허 ID들의 해시값을 결합한 복합 캐시 키를 구성하여, 데이터 셋 변경 시 발생할 수 있는 stale vector index 참조 버그를 원천 차단했습니다.
4. **graceful Fallback & Rate Limiting**
   - 외부 KIPRIS API 지연 또는 장애 발생 시 프론트엔드가 중단되지 않도록 목(Mock) 데이터 폴백 구조를 갖추었으며, `slowapi`를 적용해 무분별한 API 호출을 제어했습니다.

---

## 👥 팀 구성 및 역할

| 담당 | 역할 | 주요 기여 내용 |
|------|------|----------------|
| **팀원 1** | 백엔드 엔지니어링 | FastAPI REST API 설계, KIPRIS OpenAPI 연동, DB 캐싱 및 쿼리 최적화 |
| **팀원 2** | AI / 데이터 파이프라인 | FAISS 벡터 유사도 검색 인덱싱, GPT-4o 신규성 분석 프롬프트 엔지니어링 |
| **팀원 3** | 프론트엔드 / UI·UX | Next.js 15 App Router 구현, Recharts 시각화, 요청 취소 최적화 및 인터랙션 디자인 |
