"""Experiment B: does gemini-transcribe-1 accept a YouTube URL? What format/timestamps come back?"""
import os, sys, time
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(api_version="v1beta"))
model, url = sys.argv[1], sys.argv[2]
prompt = sys.argv[3] if len(sys.argv) > 3 else None
parts = [types.Part(file_data=types.FileData(file_uri=url))]
if prompt:
    parts.append(types.Part(text=prompt))
t0 = time.time()
try:
    r = client.models.generate_content(model=model, contents=types.Content(role="user", parts=parts))
    print("TIME", round(time.time() - t0, 1), "s")
    print("USAGE", r.usage_metadata)
    txt = r.text or ""
    print("CHARS", len(txt)); print(txt[:1500]); print("..."); print(txt[-500:])
except Exception as e:
    print("ERROR", type(e).__name__, str(e)[:800])
