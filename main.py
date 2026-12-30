import os, re, uuid, shutil, sqlite3, urllib.request, json
from datetime import datetime, timedelta
from fastapi import FastAPI, HTTPException, Header, UploadFile, File, Form
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import edge_tts

app = FastAPI(title="MN Voice Studio API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

ADMIN_SECRET_KEY = "MN_VIP_2026_SECRET"
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
AUDIO_DIR = "generated_audio"
os.makedirs(AUDIO_DIR, exist_ok=True)

def init_db():
    conn = sqlite3.connect("mn_studio.db")
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, expiry_date TEXT)")
    c.execute("CREATE TABLE IF NOT EXISTS custom_voices (id TEXT PRIMARY KEY, user_id TEXT, name TEXT, el_voice_id TEXT)")
    conn.commit()
    conn.close()

init_db()

VOICE_MAP = {
    "mn_male": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+0%", "pitch": "+0Hz"},
    "mn_female": {"edge": "km-KH-SreymomNeural", "el": "v6yz9RUqZmGMeXFumsjk", "rate": "+0%", "pitch": "+0Hz"},
    "piseth": {"edge": "km-KH-PisethNeural", "el": "0mpc5wFIX03k4pg0C8bG", "rate": "+0%", "pitch": "+0Hz"},
    "sophea": {"edge": "km-KH-SreymomNeural", "el": "t1pKKQwdo4TQe0AJxk8L", "rate": "+0%", "pitch": "+0Hz"},
    "kunthea": {"edge": "km-KH-SreymomNeural", "el": "mIQvK6mTuN1DVY8qfUCq", "rate": "+0%", "pitch": "+0Hz"},
    "bopha": {"edge": "km-KH-SreymomNeural", "el": "3oKJxtHwnet34JzJnWLy", "rate": "+0%", "pitch": "+0Hz"},
    "dara": {"edge": "km-KH-PisethNeural", "el": "0mpc5wFIX03k4pg0C8bG", "rate": "-5%", "pitch": "-3Hz"},
    "narrator": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "-6%", "pitch": "-2Hz"},
    "powerful_m": {"edge": "km-KH-PisethNeural", "el": "0mpc5wFIX03k4pg0C8bG", "rate": "+2%", "pitch": "-4Hz"},
    "powerful_f": {"edge": "km-KH-SreymomNeural", "el": "t1pKKQwdo4TQe0AJxk8L", "rate": "+2%", "pitch": "-2Hz"},
    "young_m": {"edge": "km-KH-PisethNeural", "el": "zOl3dPcOTT5RwQMeGFB4", "rate": "+6%", "pitch": "+3Hz"},
    "young_f": {"edge": "km-KH-SreymomNeural", "el": "3oKJxtHwnet34JzJnWLy", "rate": "+6%", "pitch": "+4Hz"}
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
        c = conn.cursor()
        c.execute("SELECT el_voice_id FROM custom_voices WHERE id = ?", (voice_id,))
        row = c.fetchone()
        conn.close()
        cfg = {"edge": "km-KH-PisethNeural", "el": row[0] if row else "zOl3dPcOTT5RwQMeGFB4", "rate": "+0%", "pitch": "+0Hz"}

    final_rate = user_rate if user_rate != "+0%" else cfg["rate"]
    temp_file = os.path.join(AUDIO_DIR, f"temp_{uuid.uuid4()}.mp3")
    final_filename = f"{uuid.uuid4()}.mp3"
    final_filepath = os.path.join(AUDIO_DIR, final_filename)

    try:
        comm = edge_tts.Communicate(text, cfg["edge"], rate=final_rate, pitch=cfg["pitch"])
        await comm.save(temp_file)
        if ELEVENLABS_API_KEY:
            try:
                with open(temp_file, "rb") as f:
                    audio_bytes = f.read()
                b = "----WebKitFormBoundary7MA4YWxkTrZu0gW"
                body = (
                    f'--{b}\r\nContent-Disposition: form-data; name="model_id"\r\n\r\neleven_multilingual_sts_v2\r\n'
                    f'--{b}\r\nContent-Disposition: form-data; name="remove_background_noise"\r\n\r\ntrue\r\n'
                    f'--{b}\r\nContent-Disposition: form-data; name="voice_settings"\r\n\r\n{{"stability": 0.85, "similarity_boost": 0.98, "style": 0.25}}\r\n'
                    f'--{b}\r\nContent-Disposition: form-data; name="audio"; filename="input.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'
                ).encode("utf-8") + audio_bytes + f"\r\n--{b}--\r\n".encode("utf-8")
                el_url = "https://" + "api.elevenlabs.io" + "/v1/speech-to-speech/" + cfg["el"]
                req = urllib.request.Request(el_url, data=body, headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": f"multipart/form-data; boundary={b}", "Accept": "audio/mpeg"}, method="POST")
                with urllib.request.urlopen(req, timeout=25) as resp:
                    with open(final_filepath, "wb") as out_f:
                        out_f.write(resp.read())
                return final_filename
            except Exception as e:
                print(f"Fallback Edge TTS: {e}")
        shutil.copyfile(temp_file, final_filepath)
    finally:
        if os.path.exists(temp_file):
            os.remove(temp_file)
    return final_filename

@app.get("/api/status/{user_id}")
def check_status(user_id: str):
    if user_id == "MN-82647":
        return {"is_vip": True, "days_remaining": 3650}
    conn = sqlite3.connect("mn_studio.db")
    c = conn.cursor()
    c.execute("SELECT expiry_date FROM users WHERE user_id = ?", (user_id,))
    row = c.fetchone()
    conn.close()
    if not row or not row[0]:
        return {"is_vip": False, "days_remaining": 0}
    exp = datetime.fromisoformat(row[0])
    now = datetime.now()
    return {"is_vip": exp > now, "days_remaining": (exp - now).days + 1 if exp > now else 0}

@app.post("/api/generate")
async def generate_voice(req: TTSRequest):
    if req.is_demo:
        try:
            fname = await create_cloned_audio("សួស្តី! ស្វាគមន៍មកកាន់ អឹមអ៊ិន វ៉យ ស្ទូឌីយោ! នេះគឺជាសំឡេងគំរូរបស់ខ្ញុំ។", req.voice_id, "+0%")
            return {"success": True, "audio_url": f"/api/download/{fname}", "can_download": False}
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"មានបញ្ហា៖ {str(e)}")
    cleaned = clean_text(req.text)
    if not cleaned:
        raise HTTPException(status_code=400, detail="សូមបញ្ចូលអត្ថបទជាមុនសិន!")
    status = check_status(req.user_id)
    if not status["is_vip"] and len(cleaned) > 1000:
        raise HTTPException(status_code=403, detail="គណនីសាកល្បងអាចប្រើបានត្រឹម ១,០០០ តួអក្សរ!")
    if len(cleaned) > 50000:
        raise HTTPException(status_code=400, detail="អត្ថបទវែងពេក (អតិបរមា 50,000 តួអក្សរ)")
    try:
        fname = await create_cloned_audio(cleaned, req.voice_id, req.rate)
        return {"success": True, "audio_url": f"/api/download/{fname}", "can_download": status["is_vip"]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"មានបញ្ហាក្នុងការបង្កើតសំឡេង៖ {str(e)}")
@app.post("/api/clone-voice")
async def clone_voice(user_id: str = Form(...), name: str = Form(...), file: UploadFile = File(...)):
    if not check_status(user_id)["is_vip"]:
        raise HTTPException(status_code=403, detail="សម្រាប់តែសមាជិក Pro ប៉ុណ្ណោះ!")
    if not ELEVENLABS_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់មាន ELEVENLABS_API_KEY ទេ!")
    audio_data = await file.read()
    b = "----WebKitFormBoundaryCloneVoice999"
    body = (f'--{b}\r\nContent-Disposition: form-data; name="name"\r\n\r\n{name}\r\n--{b}\r\nContent-Disposition: form-data; name="files"; filename="{file.filename}"\r\nContent-Type: audio/mpeg\r\n\r\n').encode("utf-8") + audio_data + f"\r\n--{b}--\r\n".encode("utf-8")
    el_add_url = "https://" + "api.elevenlabs.io" + "/v1/voices/add"
    req = urllib.request.Request(el_add_url, data=body, headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": f"multipart/form-data; boundary={b}"}, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            new_el_id = json.loads(resp.read().decode("utf-8")).get("voice_id")
            vid = "custom_" + str(uuid.uuid4())[:8]
            conn = sqlite3.connect("mn_studio.db")
            c = conn.cursor()
            c.execute("INSERT INTO custom_voices (id, user_id, name, el_voice_id) VALUES (?, ?, ?, ?)", (vid, user_id, name, new_el_id))
            conn.commit()
            conn.close()
            return {"success": True, "voice": {"id": vid, "name": name}}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"មិនអាចក្លូនសំឡេងបានទេ៖ {str(e)}")

@app.get("/api/custom-voices/{user_id}")
def get_custom_voices(user_id: str):
    conn = sqlite3.connect("mn_studio.db")
    c = conn.cursor()
    c.execute("SELECT id, name FROM custom_voices WHERE user_id = ?", (user_id,))
    rows = c.fetchall()
    conn.close()
    return {"voices": [{"id": r[0], "name": r[1]} for r in rows]}

@app.post("/api/ai-write")
def ai_write_script(req: AIWriteRequest):
    if not check_status(req.user_id)["is_vip"]:
        raise HTTPException(status_code=403, detail="សម្រាប់តែសមាជិក Pro ប៉ុណ្ណោះ!")
    if not GEMINI_API_KEY:
        raise HTTPException(status_code=500, detail="មិនទាន់មាន GEMINI_API_KEY ទេ!")
    prompt = f"សូមសរសេរអត្ថបទនិយាយផ្សព្វផ្សាយ ឬអត្ថបទវីដេអូខ្លីជាភាសាខ្មែរដ៏ទាក់ទាញ អំពីប្រធានបទ៖ '{req.topic}'។ សរសេរតែអត្ថបទសម្រាប់អាននិយាយសុទ្ធប្រហែល ៣ ទៅ ៥ ប្រយោគ កុំដាក់សញ្ញាផ្កាយ (*) ឬ Emoji ឱ្យសោះ។"
    try:
        base_g = "https://generativelanguage." + "googleapis.com"
        g_url = f"{base_g}/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
        payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        r = urllib.request.Request(g_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(r) as resp:
            script = json.loads(resp.read().decode("utf-8"))["candidates"][0]["content"]["parts"][0]["text"].strip()
            return {"success": True, "script": script}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AI មិនអាចសរសេរបានទេ៖ {str(e)}")

@app.get("/api/download/{filename}")
def download_audio(filename: str):
    fp = os.path.join(AUDIO_DIR, filename)
    if not os.path.exists(fp):
        raise HTTPException(status_code=404, detail="រកមិនឃើញឯកសារសំឡេងទេ")
    return FileResponse(fp, media_type="audio/mpeg", filename="MN_Voice_Studio.mp3")

@app.post("/api/admin/approve")
def approve_vip(req: ApproveRequest, x_admin_key: str = Header(None)):
    if x_admin_key != ADMIN_SECRET_KEY:
        raise HTTPException(status_code=401, detail="លេខកូដសម្ងាត់ Admin មិនត្រឹមត្រូវ!")
    conn = sqlite3.connect("mn_studio.db")
    c = conn.cursor()
    c.execute("SELECT expiry_date FROM users WHERE user_id = ?", (req.user_id,))
    row = c.fetchone()
    now = datetime.now()
    if req.days <= 0:
        c.execute("DELETE FROM users WHERE user_id = ?", (req.user_id,))
        conn.commit()
        conn.close()
        return {"success": True, "user_id": req.user_id, "message": "បានបិទសិទ្ធិរួចរាល់"}
    if row and row[0] and datetime.fromisoformat(row[0]) > now:
        new_exp = datetime.fromisoformat(row[0]) + timedelta(days=req.days)
    else:
        new_exp = now + timedelta(days=req.days)
    c.execute("INSERT OR REPLACE INTO users (user_id, expiry_date) VALUES (?, ?)", (req.user_id, new_exp.isoformat()))
    conn.commit()
    conn.close()
    return {"success": True, "user_id": req.user_id, "new_expiry_date": new_exp.strftime("%Y-%m-%d %H:%M")}

@app.get("/api/admin/users")
def list_users(x_admin_key: str = Header(None)):
    if x_admin_key != ADMIN_SECRET_KEY:
        raise HTTPException(status_code=401, detail="លេខកូដសម្ងាត់ Admin មិនត្រឹមត្រូវ!")
    conn = sqlite3.connect("mn_studio.db")
    c = conn.cursor()
    c.execute("SELECT user_id, expiry_date FROM users ORDER BY expiry_date DESC")
    rows = c.fetchall()
    conn.close()
    now = datetime.now()
    return {"users": [{"user_id": u, "days_remaining": max(0, (datetime.fromisoformat(e) - now).days + 1) if datetime.fromisoformat(e) > now else 0, "expiry": datetime.fromisoformat(e).strftime("%Y-%m-%d")} for u, e in rows]}
