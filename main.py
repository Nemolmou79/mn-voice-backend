import os
import re
import uuid
import sqlite3
import urllib.request
import json
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="MN Voice Studio API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

ADMIN_SECRET_KEY = "MN_VIP_2026_SECRET"
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "")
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
    "sokha": "zOl3dPcOTT5RwQMeGFB4",
    "bopha": "v6yz9RUqZmGMeXFumsjk",
    "dara": "zOl3dPcOTT5RwQMeGFB4"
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

    if not ELEVENLABS_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់បានដាក់ ELEVENLABS_API_KEY ក្នុង Server ទេ!")

    el_voice_id = VOICE_MAP.get(req.voice_id, VOICE_MAP["sokha"])
    filename = f"{uuid.uuid4()}.mp3"
    filepath = os.path.join(AUDIO_DIR, filename)

    try:
        host = "api.elevenlabs.io"
        path = f"/v1/text-to-speech/{el_voice_id}"
        url = "https://" + host + path

        payload = json.dumps({
            "text": cleaned,
            "model_id": "eleven_v4",
            "language_code": "km",
            "voice_settings": {
                "stability": 0.85,
                "similarity_boost": 0.90
            }
        }).encode("utf-8")

        request = urllib.request.Request(
            url,
            data=payload,
            headers={
                "xi-api-key": ELEVENLABS_API_KEY,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg"
            },
            method="POST"
        )
        with urllib.request.urlopen(request) as resp:
            with open(filepath, "wb") as f:
                f.write(resp.read())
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
    return FileResponse(filepath, media_type="audio/mpeg", filename="MN_Voice_Studio.mp3")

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
