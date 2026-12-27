import os
import re
import uuid
import sqlite3
import urllib.request
import json
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Form
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import edge_tts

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
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS custom_voices (
            id TEXT PRIMARY KEY,
            user_id TEXT,
            name TEXT,
            el_voice_id TEXT
        )
    """)
    conn.commit()
    conn.close()

init_db()

VOICE_MAP = {
    "mn_male": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+0%", "pitch": "+0Hz"},
    "mn_female": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+0%", "pitch": "+0Hz"},
    "piseth": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+0%", "pitch": "-2Hz"},
    "sophea": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+0%", "pitch": "+2Hz"},
    "kunthea": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "-5%", "pitch": "+4Hz"},
    "bopha": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+5%", "pitch": "+3Hz"},
    "dara": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "-5%", "pitch": "-5Hz"},
    "narrator": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "-8%", "pitch": "-3Hz"},
    "powerful_m": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+2%", "pitch": "-6Hz"},
    "powerful_f": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+2%", "pitch": "-2Hz"},
    "young_m": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+8%", "pitch": "+5Hz"},
    "young_f": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+8%", "pitch": "+6Hz"}
}

def clean_text(text: str) -> str:
    text = re.sub(r'\[pause:[^\]]+\]', ' ។ ', text)
    return re.sub(r'[^\w\s\u1780-\u17FF.,!?។៕៖-]', '', text).strip()

class TTSRequest(BaseModel):
    user_id: str
    text: str
    voice_id: str = "mn_male"
    rate: str = "+0%"
    is_demo: bool = False

class ApproveRequest(BaseModel):
    user_id: str
    days: int = 30

class AIWriteRequest(BaseModel):
    user_id: str
    topic: str

async def create_cloned_audio(text: str, voice_id: str, user_rate: str) -> str:
    cfg = VOICE_MAP.get(voice_id)
    if not cfg:
        conn = sqlite3.connect("mn_studio.db")
        cursor = conn.cursor()
        cursor.execute("SELECT el_voice_id FROM custom_voices WHERE id = ?", (voice_id,))
        row = cursor.fetchone()
        conn.close()
        el_id = row[0] if row else "zOl3dPcOTT5RwQMeGFB4"
        cfg = {"edge": "km-KH-PisethNeural", "el": el_id, "rate": "+0%", "pitch": "+0Hz"}

    final_rate = user_rate if user_rate != "+0%" else cfg["rate"]
    temp_file = os.path.join(AUDIO_DIR, f"temp_{uuid.uuid4()}.mp3")
    final_filename = f"{uuid.uuid4()}.mp3"
    final_filepath = os.path.join(AUDIO_DIR, final_filename)

    try:
        communicate = edge_tts.Communicate(text, cfg["edge"], rate=final_rate, pitch=cfg["pitch"])
        await communicate.save(temp_file)

        with open(temp_file, "rb") as f:
            audio_bytes = f.read()

        boundary = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="model_id"\r\n\r\n'
            f"eleven_multilingual_sts_v2\r\n"
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="voice_settings"\r\n\r\n'
            f'{{"stability": 0.78, "similarity_boost": 0.85}}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="audio"; filename="input.mp3"\r\n'
            f"Content-Type: audio/mpeg\r\n\r\n"
        ).encode("utf-8") + audio_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

        url = "https://" + "api.elevenlabs.io" + f"/v1/speech-to-speech/{cfg['el']}"
        req = urllib.request.Request(
            url, data=body,
            headers={
                "xi-api-key": ELEVENLABS_API_KEY,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Accept": "audio/mpeg"
            },
            method="POST"
        )
        with urllib.request.urlopen(req) as resp:
            with open(final_filepath, "wb") as out_f:
                out_f.write(resp.read())
    finally:
        if os.path.exists(temp_file):
            os.remove(temp_file)

    return final_filename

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
        return {"is_vip": True, "days_remaining": (expiry - now).days + 1}
    return {"is_vip": False, "days_remaining": 0}

@app.post("/api/generate")
async def generate_voice(req: TTSRequest):
    if not ELEVENLABS_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់បានដាក់ ELEVENLABS_API_KEY ក្នុង Server ទេ!")

    if req.is_demo:
        demo_txt = "សួស្តី! ស្វាគមន៍មកកាន់ អឹមអ៊ិន វ៉យ ស្ទូឌីយោ! នេះគឺជាសំឡេងគំរូរបស់ខ្ញុំ។"
        try:
            fname = await create_cloned_audio(demo_txt, req.voice_id, "+0%")
            return {"success": True, "audio_url": f"/api/download/{fname}", "can_download": False}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"មានបញ្ហា៖ {str(e)}")

    cleaned = clean_text(req.text)
    if not cleaned:
        raise HTTPException(status_code=400, detail="សូមបញ្ចូលអត្ថបទជាមុនសិន!")

    status = check_status(req.user_id)
    if not status["is_vip"] and len(cleaned) > 1000:
        raise HTTPException(status_code=403, detail="គណនីសាកល្បងអាចប្រើបានត្រឹម ១,០០០ តួអក្សរ! សូមដំឡើងទៅ Pro ដើម្បីប្រើរហូតដល់ ៥០,០០០ តួអក្សរ។")
    if len(cleaned) > 50000:
        raise HTTPException(status_code=400, detail="អត្ថបទវែងពេក (អតិបរមា 50,000 តួអក្សរ)")

    try:
        fname = await create_cloned_audio(cleaned, req.voice_id, req.rate)
        return {"success": True, "audio_url": f"/api/download/{fname}", "can_download": status["is_vip"]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"មានបញ្ហាក្នុងការបង្កើតសំឡេង៖ {str(e)}")

@app.post("/api/clone-voice")
async def clone_voice(user_id: str = Form(...), name: str = Form(...), file: UploadFile = File(...)):
    status = check_status(user_id)
    if not status["is_vip"]:
        raise HTTPException(status_code=403, detail="មុខងារក្លូនសំឡេងផ្ទាល់ខ្លួន សម្រាប់តែសមាជិក Pro ប៉ុណ្ណោះ!")
    if not ELEVENLABS_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់មាន ELEVENLABS_API_KEY ទេ!")

    audio_data = await file.read()
    boundary = "----WebKitFormBoundaryCloneVoice999"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="name"\r\n\r\n'
        f"{name}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="files"; filename="{file.filename}"\r\n'
        f"Content-Type: audio/mpeg\r\n\r\n"
    ).encode("utf-8") + audio_data + f"\r\n--{boundary}--\r\n".encode("utf-8")

    url = "https://" + "api.elevenlabs.io" + "/v1/voices/add"
    req = urllib.request.Request(
        url, data=body,
        headers={
            "xi-api-key": ELEVENLABS_API_KEY,
            "Content-Type": f"multipart/form-data; boundary={boundary}"
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
            new_el_id = res_data.get("voice_id")
            vid = "custom_" + str(uuid.uuid4())[:8]
            conn = sqlite3.connect("mn_studio.db")
            cursor = conn.cursor()
            cursor.execute("INSERT INTO custom_voices (id, user_id, name, el_voice_id) VALUES (?, ?, ?, ?)", (vid, user_id, name, new_el_id))
            conn.commit()
            conn.close()
            return {"success": True, "voice": {"id": vid, "name": name}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"មិនអាចក្លូនសំឡេងបានទេ៖ {str(e)}")

@app.get("/api/custom-voices/{user_id}")
def get_custom_voices(user_id: str):
    conn = sqlite3.connect("mn_studio.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, name FROM custom_voices WHERE user_id = ?", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return {"voices": [{"id": r[0], "name": r[1]} for r in rows]}

@app.post("/api/ai-write")
def ai_write_script(req: AIWriteRequest):
    status = check_status(req.user_id)
    if not status["is_vip"]:
        raise HTTPException(status_code=403, detail="មុខងារ AI សរសេរអត្ថបទ សម្រាប់តែសមាជិក Pro ប៉ុណ្ណោះ!")
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់មាន GEMINI_API_KEY ក្នុង Server ទេ!")

    prompt = (
        f"សូមសរសេរអត្ថបទនិយាយផ្សព្វផ្សាយ ឬអត្ថបទវីដេអូខ្លីជាភាសាខ្មែរដ៏ទាក់ទាញ ធម្មជាតិ និងពិរោះរណ្តំ អំពីប្រធានបទ៖ '{req.topic}'។ "
        "សរសេរតែអត្ថបទសម្រាប់អាននិយាយសុទ្ធប្រហែល ៣ ទៅ ៥ ប្រយោគ កុំដាក់សញ្ញាផ្កាយ (*) ឬ Emoji ឱ្យសោះ ហើយបម្លែងពាក្យអង់គ្លេសទៅជាសូរសំឡេងអក្សរខ្មែរ។"
    )
    try:
        g_host = "https://googleapis.com"
        g_path = f"/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        url = "https://" + g_host + g_path
        payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        r = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(r) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            script = data["candidates"][0]["content"]["parts"][0]["text"].strip()
            return {"success": True, "script": script}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI មិនអាចសរសេរបានទេ៖ {str(e)}")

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
    if req.days <= 0:
        cursor.execute("DELETE FROM users WHERE user_id = ?", (req.user_id,))
        conn.commit()
        conn.close()
        return {"success": True, "user_id": req.user_id, "message": "បានបិទសិទ្ធិរួចរាល់"}

    if row and row[0] and datetime.fromisoformat(row[0]) > now:
        new_expiry = datetime.fromisoformat(row[0]) + timedelta(days=req.days)
    else:
        new_expiry = now + timedelta(days=req.days)

    cursor.execute("INSERT OR REPLACE INTO users (user_id, expiry_date) VALUES (?, ?)", (req.user_id, new_expiry.isoformat()))
    conn.commit()
    conn.close()
    return {"success": True, "user_id": req.user_id, "new_expiry_date": new_expiry.strftime("%Y-%m-%d %H:%M")}

@app.get("/api/admin/users")
def list_users(x_admin_key: str = Header(None)):
    if x_admin_key != ADMIN_SECRET_KEY:
        raise HTTPException(status_code=401, detail="លេខកូដសម្ងាត់ Admin មិនត្រឹមត្រូវ!")

    conn = sqlite3.connect("mn_studio.db")
    cursor = conn.cursor()
    cursor.execute("SELECT user_id, expiry_date FROM users ORDER BY expiry_date DESC")
    rows = cursor.fetchall()
    conn.close()

    now = datetime.now()
    result = []
    for uid, exp in rows:
        dt = datetime.fromisoformat(exp)
        days = max(0, (dt - now).days + 1) if dt > now else 0
        result.append({"user_id": uid, "days_remaining": days, "expiry": dt.strftime("%Y-%m-%d")})
    return {"users": result}
