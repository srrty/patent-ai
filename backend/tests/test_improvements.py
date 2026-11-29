import pytest
import os
import sys

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_BACKEND_DIR = os.path.dirname(_THIS_DIR)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

import cache
import schemas
import llm
import filters
from kipris import STALE_CLAIMS_PLACEHOLDER


def test_faiss_cache_key_generation():
    """FAISS 캐시 키 정확성 검증: 쿼리, 특허 ID, 소스 구분"""
    pids_a = ["1020210001", "1020210002"]
    pids_b = ["1020210003", "1020210004"]
    
    key_a1 = cache.make_faiss_cache_key("스마트폰", pids_a, source="kipris")
    key_a2 = cache.make_faiss_cache_key("스마트폰", pids_a, source="kipris")
    assert key_a1 == key_a2, "동일 query + 동일 patent IDs -> 동일 캐시 키"

    key_diff_ids = cache.make_faiss_cache_key("스마트폰", pids_b, source="kipris")
    assert key_a1 != key_diff_ids, "동일 query + 다른 patent IDs -> 별도 캐시 키"

    key_mock = cache.make_faiss_cache_key("스마트폰", pids_a, source="mock")
    assert key_a1 != key_mock, "동일 query + mock vs kipris -> 서로 다른 캐시 키 (모드 오염 방지)"


def test_llm_fallback_reliability_and_schema():
    """Fallback 발생 시 고정 75점 대신 0점(미산출)과 투명한 플래그 반환 검증"""
    mock_patents = [
        {
            "rank": 1,
            "similarity_score": 0.85,
            "공개등록공보": {
                "patent_id": "KR10-1234567",
                "title": "테스트 선행특허",
                "abstract": "요약",
                "claims": ["청구항 1"],
                "applicant": "출원인",
                "inventor": "발명자",
                "application_number": "10-2024-0001",
                "application_date": "20240101",
                "doc_type": "특허"
            },
            "인용문헌": {"cited_by_count": 0, "citing_count": 0, "cited_patents": []},
            "법적상태": {"status": "등록", "status_code": "01", "last_event": "등록결정", "is_alive": True},
            "분류코드": {"ipc": [], "cpc": []}
        }
    ]

    fallback = llm._build_fallback_analysis("테스트 사용자 아이디어", mock_patents, err_msg="테스트 타임아웃")
    
    assert fallback["is_fallback"] is True
    assert fallback["novelty_score"] == 0, "임의의 고정 점수 75점 대신 0점(미산출)이어야 함"
    assert "신규성 점수를 산출하지 못했습니다" in fallback["novelty_reason"]
    assert "테스트 타임아웃" in fallback["fallback_reason"]

    # Pydantic 스키마 유효성 검사 (프론트엔드 호환성 확인)
    validated = schemas.AnalyzeResponse(**fallback)
    assert validated.novelty_score == 0
    assert validated.is_fallback is True
    assert validated.risk_level == "중간"


def test_enrichment_selection_logic():
    """필터 적용 시 최종 반환 대상에 대한 enrichment 대상 선별 로직 검증"""
    # 3개 특허 중:
    # 특허 1: 2020년 출원 (placeholder)
    # 특허 2: 2024년 출원 (placeholder)
    # 특허 3: 2024년 출원 (이미 enrich됨)
    patents = [
        {
            "rank": 1,
            "similarity_score": 0.9,
            "공개등록공보": {
                "patent_id": "P1",
                "application_date": "20200101",
                "claims": [STALE_CLAIMS_PLACEHOLDER]
            },
            "법적상태": {"status": "등록"}
        },
        {
            "rank": 2,
            "similarity_score": 0.8,
            "공개등록공보": {
                "patent_id": "P2",
                "application_date": "20240101",
                "claims": [STALE_CLAIMS_PLACEHOLDER]
            },
            "법적상태": {"status": "등록"}
        },
        {
            "rank": 3,
            "similarity_score": 0.7,
            "공개등록공보": {
                "patent_id": "P3",
                "application_date": "20240201",
                "claims": ["실제 청구항 1"]
            },
            "법적상태": {"status": "등록"}
        }
    ]

    # 필터: year_from=2024 (P1 탈락 -> P2, P3 통과)
    req = schemas.SearchRequest(query="test", year_from=2024, max_results=2)
    filtered = filters.apply_filters(patents, req)
    final_top = filtered[: req.max_results]
    
    assert len(final_top) == 2
    assert final_top[0]["공개등록공보"]["patent_id"] == "P2"
    assert final_top[1]["공개등록공보"]["patent_id"] == "P3"

    # 최종 결과 중 청구항 미보강 대상 식별
    to_enrich = [
        p for p in final_top
        if not (p.get("공개등록공보") or {}).get("claims")
        or (p["공개등록공보"]["claims"][0] if p["공개등록공보"]["claims"] else "").startswith(STALE_CLAIMS_PLACEHOLDER[:20])
    ]

    # P2만 enrich 대상이어야 함 (P3는 이미 실제 claims가 있으므로 불필요한 API 호출 방지)
    assert len(to_enrich) == 1
    assert to_enrich[0]["공개등록공보"]["patent_id"] == "P2"
