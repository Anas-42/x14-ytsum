"""Experiment C: YouTube URL + video_metadata (start/end offsets, low fps). Are timestamps absolute or relative? Token savings?"""
import os, sys, time
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(api_version="v1beta"))
model, url, start, end, fps = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], float(sys.argv[5])
part = types.Part(
    file_data=types.FileData(file_uri=url),
    video_metadata=types.VideoMetadata(start_offset=f"{start}s", end_offset=f"{end}s", fps=fps),
)
prompt = "Transcribe the speech in this video verbatim. Output one line per sentence formatted as [MM:SS] text. Do not describe music or visuals."
t0 = time.time()
try:
    r = client.models.generate_content(
        model=model,
        contents=types.Content(role="user", parts=[part, types.Part(text=prompt)]),
        config=types.GenerateContentConfig(media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW),
    )
    u = r.usage_metadata
    print("TIME", round(time.time() - t0, 1), "s | prompt_tokens", u.prompt_token_count, "| details", [(d.modality.name, d.token_count) for d in (u.prompt_tokens_details or [])], "| out", u.candidates_token_count, "| thinking", u.thoughts_token_count)
    print((r.text or "")[:700])
except Exception as e:
    print("ERROR", type(e).__name__, str(e)[:500])
