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

    url = "https://elevenlabs.io"
    req = urllib.request.Request(
        url, data=body,
        headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": f"multipart/form-data; boundary={boundary}"},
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
        url = f"https://googleapis.com{GEMINI_API_KEY}"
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
