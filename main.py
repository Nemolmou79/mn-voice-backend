import os
import re
import uuid
import wave
import sqlite3
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from google import genai

app = FastAPI(title="MN Voice Studio API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ADMIN_SECRET_KEY = "MN_VIP_2026_SECRET"
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
AUDIO_DIR = "generated_audio"
os.makedirs(AUDIO_DIR, exist_ok=True)

def init_db():
    conn = sqlite3.connect("mn_studio.db")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            expiry_date TEXT
        )
    """)
    conn.commit()
    conn.close()

init_db()

VOICE_MAP = {
    "sokha": {
        "voice_name": "Puck",
        "style": "Speak naturally in Khmer with a warm, friendly, and clear male voice:"
    },
    "bopha": {
        "voice_name": "Aoede",
        "style": "Speak naturally in Khmer with a bright, cheerful, and engaging female voice:"
    },
    "dara": {
        "voice_name": "Fenrir",
        "style": "Speak naturally in Khmer with a deep, confident, and authoritative male commercial voice:"
    }
}

def clean_text(text: str) -> str:
    return re.sub(r'[^\w\s\u1780-\u17FF.,!?។៕៖-]', '', text).strip()

class TTSRequest(BaseModel):
    user_id: str
    text: str
    voice_id: str = "sokha"

class ApproveRequest(BaseModel):
    user_id: str
    days: int = 30

@app.get("/api/status/{user_id}")
def check_status(user_id: str):
    if user_id == "MN-82647":
        return {"is_vip": True, "days_remaining": 3650}

    conn = sqlite3.connect("mn_studio.db")
    cursor = conn.cursor()
    cursor.execute("SELECT expiry_date FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()

    if not row or not row[0]:
        return {"is_vip": False, "days_remaining": 0}

    expiry = datetime.fromisoformat(row[0])
    now = datetime.now()
    if expiry > now:
        days_left = (expiry - now).days + 1
        return {"is_vip": True, "days_remaining": days_left}
    else:
        return {"is_vip": False, "days_remaining": 0}

@app.post("/api/generate")
def generate_voice(req: TTSRequest):
    cleaned = clean_text(req.text)
    if not cleaned:
        raise HTTPException(status_code=400, detail="សូមបញ្ចូលអត្ថបទជាមុនសិន!")
    if len(cleaned) > 50000:
        raise HTTPException(status_code=400, detail="អត្ថបទវែងពេក (អតិបរមា 50,000 តួអក្សរ)")

    status = check_status(req.user_id)
    if not status["is_vip"]:
        raise HTTPException(status_code=403, detail="សូមទិញកញ្ចប់សមាជិក $10.00/ខែ ជាមុនសិន!")

    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់បានដាក់ GEMINI_API_KEY ក្នុង Server ទេ!")

    voice_cfg = VOICE_MAP.get(req.voice_id, VOICE_MAP["sokha"])
    filename = f"{uuid.uuid4()}.wav"
    filepath = os.path.join(AUDIO_DIR, filename)

    try:
        client = genai.Client(api_key=GEMINI_API_KEY, http_options={"api_version": "v1alpha"})
        prompt = f"{voice_cfg['style']}\n\n{cleaned}"
        response = client.models.generate_content(
            model="gemini-2.5-flash-preview-tts",
            contents=prompt,
            config={
                "response_modalities": ["AUDIO"],
                "speech_config": {
                    "voice_config": {
                        "prebuilt_voice_config": {
                            "voice_name": voice_cfg["voice_name"]
                        }
                    }
                }
            }
        )
        pcm_data = response.candidates[0].content.parts[0].inline_data.data
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(pcm_data)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"មានបញ្ហាក្នុងការបង្កើតសំឡេង៖ {str(e)}")

    return {
        "success": True,
        "audio_url": f"/api/download/{filename}"
    }

@app.get("/api/download/{filename}")
def download_audio(filename: str):
    filepath = os.path.join(AUDIO_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="រកមិនឃើញឯកសារសំឡេងទេ")
    return FileResponse(filepath, media_type="audio/wav", filename="MN_Voice_Studio.wav")

@app.post("/api/admin/approve")
def approve_vip(req: ApproveRequest, x_admin_key: str = Header(None)):
    if x_admin_key != ADMIN_SECRET_KEY:
        raise HTTPException(status_code=401, detail="លេខកូដសម្ងាត់ Admin មិនត្រឹមត្រូវ!")

    conn = sqlite3.connect("mn_studio.db")
    cursor = conn.cursor()
    cursor.execute("SELECT expiry_date FROM users WHERE user_id = ?", (req.user_id,))
    row = cursor.fetchone()

    now = datetime.now()
    if row and row[0] and datetime.fromisoformat(row[0]) > now:
        new_expiry = datetime.fromisoformat(row[0]) + timedelta(days=req.days)
    else:
        new_expiry = now + timedelta(days=req.days)

    cursor.execute(
        "INSERT OR REPLACE INTO users (user_id, expiry_date) VALUES (?, ?)",
        (req.user_id, new_expiry.isoformat())
    )
    conn.commit()
    conn.close()

    return {
        "success": True,
        "user_id": req.user_id,
        "new_expiry_date": new_expiry.strftime("%Y-%m-%d %H:%M")
    }
