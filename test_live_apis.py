import os
import requests
from dotenv import load_dotenv

load_dotenv()

kipris_key = os.getenv("KIPRIS_API_KEY")
openai_key = os.getenv("OPENAI_API_KEY")

print("1. Checking KIPRIS API Key:", bool(kipris_key))
try:
    url = "http://plus.kipris.or.kr/openapi/rest/patUtiModInfoSearchSevice/freeSearchInfo"
    resp = requests.get(url, params={"word": "스마트워치", "accessKey": kipris_key, "docsCount": "1"}, timeout=10)
    print("KIPRIS Status Code:", resp.status_code)
    print("KIPRIS Response length:", len(resp.text))
    if "<resultCode>00</resultCode>" in resp.text or "<PatentUtilityInfo>" in resp.text or "<response>" in resp.text:
        print("✅ KIPRIS API 정상 응답!")
    else:
        print("⚠️ KIPRIS 응답 내용 일부:", resp.text[:200])
except Exception as e:
    print("❌ KIPRIS 에러:", e)

print("\n2. Checking OpenAI API Key:", bool(openai_key))
try:
    from openai import OpenAI
    client = OpenAI(api_key=openai_key)
    res = client.embeddings.create(model="text-embedding-3-small", input="테스트")
    print("✅ OpenAI Embedding API 정상 응답! 벡터 차원:", len(res.data[0].embedding))
except Exception as e:
    print("❌ OpenAI 에러:", e)
