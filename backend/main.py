import hashlib
import logging
import os
import sys

# backend 디렉터리를 sys.path 최상단에 추가 (어디서 실행하든 로컬 모듈 정상 임포트)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Tuple

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from dotenv import load_dotenv
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

# 다른 모듈이 logger를 잡기 전에 루트 로깅 구성을 먼저 적용
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

import models, schemas, crud
import filters
import config
from database import engine, get_db, Base
from kipris import (
    fetch_patent_data_from_kipris,
    fetch_trend_data_from_kipris,
    fetch_patent_detail,
    STALE_CLAIMS_PLACEHOLDER,
)
from mock_data import MOCK_SEARCH_RESPONSE
import llm

import cache
from limiter import limiter


# 환경 변수 로드 (.env 파일) — config.py에서도 이미 로드하나 명시성 위해 유지
load_dotenv()
# 필수 env 누락 체크 (경고 레벨 — 실행은 계속)
config.log_missing_env()
# 데이터베이스 테이블 생성
Base.metadata.create_all(bind=engine)
app = FastAPI(title="특허 분석 시스템 API", version="1.0.0")

# 레이트 리밋 등록 — limiter 인스턴스는 limiter.py 에서 import.
# SlowAPIMiddleware 가 FastAPI 응답이 Response 객체로 완성된 뒤 헤더를 안전하게 추가.
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# CORS 설정 — CORS_ORIGINS env로 제어 (기본 "*")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ──────────────── 다국어 검색 지원 (영어 → 한국어 자동 번역) ────────────────

def is_korean(text: str) -> bool:
    """텍스트에 한글이 포함되어 있으면 True"""
    return bool(re.search(r"[가-힣]", text))


def translate_to_korean(text: str) -> str:
    """비한국어 입력을 KIPRIS 검색에 적합한 한국어 키워드로 번역.
    한국어 입력은 그대로 반환. 번역 실패 시 원문 fallback."""
    if is_korean(text):
        return text

    try:
        from openai import OpenAI
        client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": "당신은 특허 검색용 번역가입니다. 입력된 텍스트를 한국 특허청(KIPRIS) 검색에 적합한 한국어 키워드로 번역하세요. 번역 결과만 출력하고 설명은 하지 마세요."
                },
                {"role": "user", "content": text}
            ],
            temperature=0,
            max_tokens=100,
        )
        translated = response.choices[0].message.content.strip()
        logger.info(f"번역: '{text}' → '{translated}'")
        return translated
    except Exception as e:
        logger.error(f"번역 실패, 원문 사용: {e}")
        return text
# ----------------- 팀원 작성 부분 (기본 작동 확인용) -----------------
@app.get("/")
def root():
    return {"message": "특허 분석 서버 작동 중!"}
# ---------------------------------------------------------------------
@app.post("/search", response_model=schemas.SearchResponse)
@limiter.limit(config.RATE_LIMIT_SEARCH)
def search_patents(
    request: Request,
    response: Response,
    payload: schemas.SearchRequest,
    db: Session = Depends(get_db),
):
    """
    주어진 쿼리에 대해 KIPRIS API를 검색하고 결과를 반환합니다.
    영어 등 비한국어 입력 시 자동으로 한국어로 번역해서 검색합니다.
    """
    query = translate_to_korean(payload.query)

    # 1) USE_MOCK 우선 (DB를 우회)
    if os.getenv("USE_MOCK", "false").lower() == "true":
        logger.info("USE_MOCK=true -> Mock 특허 데이터 사용 (참고: FAISS 유사도 계산 시 OpenAI 임베딩 API 호출)")
        parsed_results = list(MOCK_SEARCH_RESPONSE["results"])
        parsed_results = filters.apply_filters(parsed_results, payload)
        parsed_results = _apply_faiss_scores(parsed_results, query, source="mock")
        parsed_results = parsed_results[:payload.max_results]
        for i, p in enumerate(parsed_results):
            p["rank"] = i + 1
        return {"query": query, "cached": False, "source": "mock", "results": parsed_results}

    # 2) DB 캐시 조회 (필터/max_results는 캐시 후처리로 적용됨)
    cached = crud.get_cached_search(db, query, payload)
    if cached is not None:
        logger.info("DB cache hit: %s", query)
        return {"query": query, "cached": True, "source": "cache", "results": cached}

    # 3) 캐시 miss → KIPRIS 호출
    logger.info("DB cache miss. Fetching from KIPRIS: %s", query)
    # 검색 속도와 정확도의 균형: 상위 후보군(max_results * 2, 최소 10건) 조회
    fetch_count = max(payload.max_results * 2, 10)
    parsed_results = fetch_patent_data_from_kipris(query, docs_count=fetch_count)

    # KIPRIS 빈 결과는 빈 결과 그대로 반환 — mock 조용한 폴백 금지.
    if not parsed_results:
        logger.info("KIPRIS 결과 없음 — 빈 결과 그대로 반환 (mock 폴백 제거됨)")
        return {"query": query, "cached": False, "source": "kipris", "results": []}

    # 3-a) 필터 조건 우선 적용
    filtered_results = filters.apply_filters(parsed_results, payload)
    if not filtered_results:
        logger.info("필터 적용 후 결과 0건")
        return {"query": query, "cached": False, "source": "kipris", "results": []}

    # 3-b) 서지상세조회(Enrich) 우선 실행 (청구항 확보)
    # FAISS 유사도 계산 전에 후보 특허의 청구항을 먼저 확보하여 임베딩 및 유사도에 반영
    candidate_patents = filtered_results[:fetch_count]
    to_enrich = [
        p for p in candidate_patents
        if not (p.get("공개등록공보") or {}).get("claims")
        or (p["공개등록공보"]["claims"][0] if p["공개등록공보"]["claims"] else "").startswith(STALE_CLAIMS_PLACEHOLDER[:20])
    ]
    if to_enrich:
        logger.info("후보 특허 %d건 중 미보강 %d건에 대해 KIPRIS 상세조회(청구항 포함) 병렬 수행", len(candidate_patents), len(to_enrich))
        _enrich_top_patents_with_detail(to_enrich)
    else:
        logger.info("후보 특허 %d건 모두 상세정보(청구항) 보강 완료 상태", len(candidate_patents))

    # 청구항 확보 여부 내부 구분 및 검증 로그
    enriched_count = 0
    fallback_count = 0
    for p in candidate_patents:
        claims = (p.get("공개등록공보") or {}).get("claims") or []
        is_real_claims = bool(claims and not claims[0].startswith(STALE_CLAIMS_PLACEHOLDER[:20]))
        p["_claims_enriched"] = is_real_claims
        if is_real_claims:
            enriched_count += 1
        else:
            fallback_count += 1
    logger.info(
        "FAISS 임베딩 준비 완료: 청구항 반영 특허=%d건, 제목/초록만 반영 특허=%d건",
        enriched_count, fallback_count
    )

    # 3-c) 실제 청구항이 포함된 텍스트로 FAISS 코사인 유사도 점수 계산 및 정렬
    scored_candidates = _apply_faiss_scores(candidate_patents, query, source="kipris")

    # 3-d) 최종 상위 max_results 건 선별
    final_top_patents = scored_candidates[: payload.max_results]

    # DB 영구 저장 — parsed_results 전체를 저장 (candidate_patents의 보강분이 참조로 자동 반영됨)
    try:
        crud.save_search_results(db, query, parsed_results)
    except Exception as e:
        logger.error("DB 저장 실패 (응답은 계속): %s", e)

    # 최종 응답 rank 재부여 및 내부 임시 플래그 제거
    for i, p in enumerate(final_top_patents):
        p["rank"] = i + 1
        p.pop("_claims_enriched", None)

    return {"query": query, "cached": False, "source": "kipris", "results": final_top_patents}


def _enrich_top_patents_with_detail(patents: list, max_workers: int = 5) -> None:
    """전달된 patents 리스트 전체에 KIPRIS 서지상세조회를 병렬 실행하여
    claims/abstract/cited_patents를 in-place로 덮어쓴다.

    호출 규약:
      - 슬라이싱은 호출자가 책임 — 이 함수는 "받은 만큼 전부 enrich"한다.
      - 호출자가 parsed_results[:max_results]를 넘기면, 슬라이스 참조가 원본 dict를
        가리키므로 parsed_results의 상위 N건도 자동으로 enriched 상태가 된다.

    실패 정책:
      - 개별 상세조회 실패 → 기존 placeholder 유지 + 경고 로그
      - 집계 실패율은 INFO 로그 (M/N 성공)

    호출량:
      - 검색 1회당 KIPRIS 총 호출 = freeSearch 1 + 상세조회 len(patents)

    TODO (향후 개선): 사용자가 max_results를 점진적으로 늘릴 때(5→10),
      이미 enriched된 상위 5건은 건너뛰고 rank 6~10만 추가 enrich하는 옵션.
    """
    if not patents:
        return

    # application_number가 비어있으면 호출 대상 제외 (검색 결과 품질 문제 방지)
    tasks: list[tuple[int, str]] = []
    for idx, p in enumerate(patents):
        app_num = (p.get("공개등록공보") or {}).get("application_number") or ""
        if app_num.strip():
            tasks.append((idx, app_num.strip()))

    if not tasks:
        logger.info("상세조회 대상 없음 (application_number 누락)")
        return

    success = 0
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_idx = {
            pool.submit(fetch_patent_detail, app_num): idx
            for idx, app_num in tasks
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                detail = future.result()
            except Exception as e:
                logger.warning("상세조회 작업 예외 (idx=%d): %s", idx, e)
                continue
            if not detail:
                continue

            pub = patents[idx].setdefault("공개등록공보", {})
            if detail.get("claims"):
                pub["claims"] = detail["claims"]
            # 상세조회 abstract가 더 풍부하면 덮어쓰기 (freeSearch는 잘린 요약일 수 있음)
            if detail.get("abstract"):
                pub["abstract"] = detail["abstract"]

            cit = patents[idx].setdefault("인용문헌", {})
            if detail.get("cited_patents"):
                cit["cited_patents"] = detail["cited_patents"]
                cit["citing_count"] = len(detail["cited_patents"])

            success += 1

    logger.info("상세조회: %d/%d 성공", success, len(tasks))


@app.get("/patent/{patent_id}")
def get_patent_detail(patent_id: str, db: Session = Depends(get_db)):
    """
    단일 특허 상세 조회.
    1) /search가 채운 DB 우선 조회
    2) 없으면 mock 데이터에서 폴백 조회
    """
    patent = db.query(models.Patent).filter(models.Patent.patent_id == patent_id).first()
    if patent:
        item = crud.db_row_to_search_result_item(patent)
        return {"patent_id": patent_id, "공개등록공보": item["공개등록공보"]}

    for result in MOCK_SEARCH_RESPONSE["results"]:
        if result["공개등록공보"]["patent_id"] == patent_id:
            return {
                "patent_id": patent_id,
                "공개등록공보": result["공개등록공보"]
            }

    raise HTTPException(status_code=404, detail="Patent not found")

@app.post("/analyze", response_model=schemas.AnalyzeResponse)
@limiter.limit(config.RATE_LIMIT_ANALYZE)
def analyze_patent(request: Request, response: Response, payload: schemas.AnalyzeRequest):
    """
    사용자 아이디어와 유사 특허 리스트를 받아 신규성 분석을 수행합니다.
    """
    patents_as_dict = [p.model_dump() for p in payload.patents]
    try:
        result = llm.analyze_novelty(payload.user_idea, patents_as_dict)
        if "error" in result:
            logger.warning("analyze_patent 오류 감지 → 폴백 분석 대체: %s", result["error"])
            return llm._build_fallback_analysis(payload.user_idea, patents_as_dict, result["error"])
        return result
    except Exception as e:
        logger.error("analyze_patent 처리 중 예외 발생: %s", e)
        return llm._build_fallback_analysis(payload.user_idea, patents_as_dict, str(e))


@app.get("/trend")
@limiter.limit(config.RATE_LIMIT_TREND)
def get_trend(request: Request, response: Response, query: str):
    """
    키워드별 연도별 출원 트렌드.
    KIPRIS에서 최대 500건을 페이지네이션하여 출원연도별 실제 건수를 집계합니다.
    동일 쿼리는 메모리 캐시를 재사용합니다 (Phase 1-G.1: per-key lock 보호).
    """
    query = translate_to_korean(query)

    def _build() -> Optional[dict]:
        # fetch_trend_data_from_kipris 는 내부에서 예외 swallow 하고 빈 dict 반환.
        # 빈 trend_data 는 캐시 저장 스킵 (Phase 2-A.1 — /search 1-F 동일 원칙):
        # KIPRIS 일시 장애로 빈 결과가 캐시되면 _CACHE_MAX(50) 동안 stale lock-in.
        # trade-off: 진짜 빈 트렌드 query 도 매번 재호출 (1-F 와 동일 결정).
        result = fetch_trend_data_from_kipris(query)
        if not result.get("trend_data"):
            logger.info("Trend: 빈 결과 — 캐시 저장 스킵 (다음 요청 재시도)")
            return None
        return result

    cached = cache._get_or_build_trend_cache(query, _build)
    if cached is None:
        # 빈 결과 — _build 가 None 반환 (Phase 2-A.1, 캐시 저장 스킵).
        return {"query": query, "trend_data": [], "is_truncated": False}

    return {"query": query, "trend_data": cached["trend_data"], "is_truncated": cached["is_truncated"]}

# ──────────────── 유사도 검색 엔드포인트 (팀원 2 추가) ────────────────

from embedding import chunk_patents, build_faiss_index, search_similar


def _apply_faiss_scores(patents: list, query: str, source: str = "kipris") -> list:
    """
    KIPRIS 결과에 FAISS 코사인 유사도 점수를 적용합니다.
    특허별로 청크 중 최고 유사도를 대표 점수(Representative Score)로 사용하고 내림차순 정렬합니다.
    캐시 키는 cache.make_faiss_cache_key를 통해 query + patent_id 해시 + source를 결합하여
    데이터 변경이나 모드 전환 시 stale 인덱스가 재사용되지 않도록 방지합니다.
    """
    try:
        ids = tuple(p["공개등록공보"]["patent_id"] for p in patents)
        cache_key = cache.make_faiss_cache_key(query, ids, source=source, version="v2")

        def _build() -> Optional[Tuple]:
            chunks_local = chunk_patents(patents)
            if not chunks_local:
                return None
            return build_faiss_index(chunks_local)

        cached = cache._get_or_build_faiss_index(cache_key, _build)
        if cached is None:
            # chunks empty — FAISS 계산 스킵, 원본 순서/점수 유지
            return patents
        index, chunks = cached

        chunk_results = search_similar(query, index, chunks, top_k=len(chunks))

        # 특허 ID별 최고 유사도 점수 집계 (특허 단위 대표 점수)
        best_scores: dict[str, float] = {}
        for r in chunk_results:
            pid = r["patent_id"]
            if pid not in best_scores or r["similarity_score"] > best_scores[pid]:
                best_scores[pid] = r["similarity_score"]

        # 유사도 점수 반영 + 내림차순 정렬
        for patent in patents:
            pid = patent["공개등록공보"]["patent_id"]
            patent["similarity_score"] = best_scores.get(pid, 0.0)

        patents.sort(key=lambda p: p["similarity_score"], reverse=True)

        # rank 재부여
        for i, patent in enumerate(patents):
            patent["rank"] = i + 1

    except Exception as e:
        logger.error("FAISS 유사도 계산 실패, 기본 순서 유지: %s", e)

    return patents

# --- 수정
@app.post("/similarity", response_model=schemas.SimilarityResponse)
@limiter.limit(config.RATE_LIMIT_SIMILARITY)
def similarity_search(request: Request, response: Response, payload: schemas.SimilarityRequest):
    """
    사용자 쿼리 → KIPRIS 실제 데이터 → 청킹 → OpenAI 임베딩 → 코사인 유사도 FAISS → TOP K 청크 반환
    청크 단위의 세부 유사도(Section-level Chunk Similarity)를 반환합니다.
    """
    query = translate_to_korean(payload.query)
    top_k = payload.top_k

    # 1. KIPRIS에서 실제 특허 데이터 가져오기 (Mock 모드 분기)
    if os.getenv("USE_MOCK", "false").lower() == "true":
        source = "mock"
        logger.info("Similarity: USE_MOCK=true -> Mock 특허 데이터 사용")
        kipris_results = list(MOCK_SEARCH_RESPONSE["results"])
    else:
        source = "kipris"
        kipris_results = fetch_patent_data_from_kipris(query, docs_count=max(top_k * 2, 10))
        if not kipris_results:
            logger.info("Similarity: KIPRIS 결과 없음 — 빈 결과 그대로 반환")
            return {"query": query, "total_chunks": 0, "source": source, "results": []}
        # 청구항 보강 (상세조회 병렬 실행)
        to_enrich = [
            p for p in kipris_results
            if not (p.get("공개등록공보") or {}).get("claims")
            or (p["공개등록공보"]["claims"][0] if p["공개등록공보"]["claims"] else "").startswith(STALE_CLAIMS_PLACEHOLDER[:20])
        ]
        if to_enrich:
            _enrich_top_patents_with_detail(to_enrich)

    # 2. FAISS 인덱스 (캐시 재사용, query + patent_id 해시 + source 결합 키 적용)
    ids = tuple(p["공개등록공보"]["patent_id"] for p in kipris_results)
    cache_key = cache.make_faiss_cache_key(query, ids, source=source, version="v2")

    def _build() -> Optional[Tuple]:
        chunks_local = chunk_patents(kipris_results)
        if not chunks_local:
            return None
        return build_faiss_index(chunks_local)

    cached_build = cache._get_or_build_faiss_index(cache_key, _build)
    if cached_build is None:
        return {"query": query, "total_chunks": 0, "source": source, "results": []}
    index, chunks = cached_build

    # 3. 유사도 검색 (청크 단위 유사도)
    results = search_similar(query, index, chunks, top_k=top_k)

    return {
        "query": query,
        "total_chunks": len(chunks),
        "source": source,
        "results": results,
    }
