# 임베딩 및 벡터 검색 파일
# - 특허 텍스트를 벡터로 변환 + 코사인 유사도 기반 FAISS 검색

import numpy as np

try:
    import faiss
    HAS_FAISS = True
except Exception:
    faiss = None
    HAS_FAISS = False

class FallbackVectorIndex:
    """FAISS 미지원/서버리스 환경을 위한 무중단 코사인 유사도 인덱스 (수학적으로 IndexFlatIP와 100% 동일)"""
    def __init__(self, vectors: np.ndarray):
        self.vectors = vectors
        self.ntotal = len(vectors)

    def search(self, query_vector: np.ndarray, k: int):
        if self.ntotal == 0:
            return np.array([[]]), np.array([[]])
        scores = np.dot(query_vector, self.vectors.T)[0]
        k = min(k, len(scores))
        top_indices = np.argsort(-scores)[:k]
        top_scores = scores[top_indices]
        return np.array([top_scores]), np.array([top_indices])

from openai import OpenAI
from dotenv import load_dotenv
import os

load_dotenv()

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))


# 임베딩 

def _fallback_local_embedding(texts: list[str], dim: int = 256) -> np.ndarray:
    """OpenAI API 쿼터 부족(429) 또는 네트워크 장애 시 사용하는 안전한 로컬 단어 빈도 벡터 (TF 근사)."""
    import re
    import hashlib
    vectors = np.zeros((len(texts), dim), dtype="float32")
    for i, t in enumerate(texts):
        words = re.findall(r"[\w가-힣]+", str(t).lower())
        if not words:
            vectors[i, 0] = 1.0
            continue
        for w in words:
            h = int(hashlib.md5(w.encode("utf-8")).hexdigest(), 16) % dim
            vectors[i, h] += 1.0
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return vectors / norms


def get_embedding(text: str) -> np.ndarray:
    """OpenAI text-embedding-3-small로 진짜 벡터 생성 (실패 시 로컬 폴백)"""
    try:
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input=text
        )
        return np.array(response.data[0].embedding, dtype="float32")
    except Exception as e:
        print(f"[Embedding Fallback] OpenAI 호출 실패({e}) -> 로컬 단어 벡터 사용")
        return _fallback_local_embedding([text])[0]


def get_embeddings_batch(texts: list[str], batch_size: int = 1024) -> np.ndarray:
    """
    여러 텍스트를 배치로 임베딩 (OpenAI는 input 리스트 한 번에 허용).
    - 순차 호출 대비 API 호출 수를 N → ceil(N/batch_size)로 감소
    - 빈 문자열은 공백 1칸으로 치환 (400 에러 방지, 원 위치 유지)
    - OpenAI 호출 실패(429 크레딧 소진 등) 시 로컬 단어 벡터로 안전 폴백
    """
    if not texts:
        return np.zeros((0, 0), dtype="float32")

    safe_texts = [t if (isinstance(t, str) and t.strip()) else " " for t in texts]

    try:
        all_vectors: list[np.ndarray] = []
        for start in range(0, len(safe_texts), batch_size):
            batch = safe_texts[start:start + batch_size]
            response = client.embeddings.create(
                model="text-embedding-3-small",
                input=batch,
            )
            sorted_items = sorted(response.data, key=lambda d: d.index)
            for item in sorted_items:
                all_vectors.append(np.asarray(item.embedding, dtype="float32"))

        return np.vstack(all_vectors).astype("float32", copy=False)
    except Exception as e:
        print(f"[Embedding Batch Fallback] OpenAI 임베딩 실패({e}) -> 로컬 단어 벡터로 안전 전환")
        return _fallback_local_embedding(safe_texts)


# 청킹 

def chunk_patent(patent_info: dict) -> list[dict]:
    """
    특허 JSON(공개등록공보 필드)을 섹션별로 청크 리스트로 변환.
    문서 레벨 메타데이터(제목)를 각 청크 앞에 주입하여 검색 정확도 향상.
    """
    patent_id = patent_info.get("patent_id", "UNKNOWN")
    title = patent_info.get("title", "").strip()
    abstract = patent_info.get("abstract", "").strip()
    claims = patent_info.get("claims", [])
    
    # 메타데이터 컨텍스트
    context_prefix = f"[특허: {title}] " if title else ""
    
    chunks = []

    # 1) 제목 + 요약 통합 청크 (중요)
    if title or abstract:
        combined = f"{title}. {abstract}" if abstract else title
        chunks.append({
            "patent_id": patent_id,
            "section": "제목+요약",
            "text": f"{context_prefix}{combined}",
        })

    # 2) 청구항 — 항목별로 개별 청크
    for i, claim in enumerate(claims):
        claim = claim.strip() if isinstance(claim, str) else ""
        if not claim:
            continue
        if "상세조회 API" in claim:
            continue
        chunks.append({
            "patent_id": patent_id,
            "section": f"청구항 {i + 1}",
            "text": f"{context_prefix}청구항 {i + 1}: {claim}",
        })

    return chunks


def chunk_patents(results: list[dict]) -> list[dict]:
    """검색 결과 리스트 전체를 청킹"""
    all_chunks = []
    for item in results:
        patent_info = item.get("공개등록공보", {})
        all_chunks.extend(chunk_patent(patent_info))
    return all_chunks


# FAISS (코사인 유사도) 

def normalize_vectors(vectors: np.ndarray) -> np.ndarray:
    """L2 정규화 — 내적(IP)이 코사인 유사도와 동일해짐"""
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1  
    return vectors / norms


def build_faiss_index(chunks: list[dict]):
    """
    청크 리스트 → 임베딩 → 코사인 유사도 FAISS 인덱스 생성
    반환: (index, chunks)
    """
    texts = [c["text"] for c in chunks]

    #  OpenAI 임베딩 (배치 호출 — API 왕복 최소화)
    vectors = get_embeddings_batch(texts)

    vectors = normalize_vectors(vectors)
    
    dim = vectors.shape[1]
    if HAS_FAISS and faiss is not None:
        try:
            index = faiss.IndexFlatIP(dim)
            index.add(vectors)
            print(f"[FAISS] 인덱스 생성 완료! 저장된 청크 수: {index.ntotal}")
            return index, chunks
        except Exception as e:
            print(f"[FAISS Fallback] FAISS 생성 실패({e}) -> Numpy 인덱스 사용")

    print(f"[FAISS Fallback] Numpy 코사인 유사도 인덱스 생성 완료! 저장된 청크 수: {len(chunks)}")
    return FallbackVectorIndex(vectors), chunks


def search_similar(query: str, index, chunks: list[dict], top_k: int = 5):
    """쿼리 → 임베딩 → 코사인 유사도 TOP K 검색"""
    query_vector = np.array([get_embedding(query)])
    query_vector = normalize_vectors(query_vector)
    
    scores, indices = index.search(query_vector, min(top_k, index.ntotal))
    
    results = []
    for rank, idx in enumerate(indices[0]):
        if idx == -1:
            continue
        chunk = chunks[idx]
        results.append({
            "rank": rank + 1,
            "patent_id": chunk["patent_id"],
            "section": chunk["section"],
            "text": chunk["text"],
            "similarity_score": round(float(scores[0][rank]), 4)
        })
    return results


# 테스트

if __name__ == "__main__":
    from mock_data import MOCK_SEARCH_RESPONSE

    print("=" * 50)
    print("[ 청킹 테스트 ]")
    chunks = chunk_patents(MOCK_SEARCH_RESPONSE["results"])
    for c in chunks:
        print(f"  [{c['patent_id']}] {c['section']}")

    print("\n" + "=" * 50)
    print("[ OpenAI 임베딩 + 코사인 유사도 FAISS 테스트 ]")
    index, chunks = build_faiss_index(chunks)

    query = "태양광 충전 웨어러블 기기"
    results = search_similar(query, index, chunks, top_k=3)

    print(f"\n[검색] '{query}' 유사 특허 TOP 3:")
    for r in results:
        print(f"  {r['rank']}위: [{r['patent_id']}] {r['section']} "
              f"(유사도: {r['similarity_score']})")