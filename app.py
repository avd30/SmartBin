"""Campus Bin Alert: a small Flask + SQLite web app.
Run locally:  pip install -r requirements.txt && python app.py   (http://localhost:5000)
"""
import base64, io, os, re, sqlite3, time
from flask import Flask, Response, g, jsonify, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

DB = os.environ.get("DB_PATH", "binalert.db")
ALLOWED_DOMAIN = os.environ.get("ALLOWED_DOMAIN", "").lower().lstrip("@")   # e.g. "college.edu"; empty = any email (demo)
LIMIT = int(os.environ.get("DAILY_LIMIT", "5"))
TZ_OFFSET_MIN = int(os.environ.get("TZ_OFFSET_MIN", "330"))                 # IST, used for "today"
PUBLIC_URL = os.environ.get("PUBLIC_URL", "").rstrip("/")                   # optional, used inside QR codes

app = Flask(__name__, static_folder="static", static_url_path="")
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-before-deploying")
app.config.update(SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=3 * 1024 * 1024)

BINS = [("T101", "Tower, 1st floor lobby"), ("T102", "Tower, 1st floor corridor"), ("T201", "Tower, 2nd floor"),
        ("T202", "Tower, 2nd floor classrooms"), ("T301", "Tower, 3rd floor"), ("T302", "Tower, 3rd floor library"),
        ("T401", "Tower, 4th floor"), ("T402", "Tower, 4th floor faculty wing"), ("C001", "Canteen entrance"),
        ("C002", "Canteen seating area"), ("H001", "Hostel gate"), ("G001", "Main gate")]
DEMO = {"student": ("Demo Student", "student@demo.local"), "worker": ("Ramesh Kumar", "worker@demo.local"),
        "supervisor": ("Cleaning Supervisor", "supervisor@demo.local")}

def now_ms(): return int(time.time() * 1000)
def day_start_ms():
    off = TZ_OFFSET_MIN * 60000
    return ((now_ms() + off) // 86400000) * 86400000 - off

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB); g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(_):
    d = g.pop("db", None)
    if d: d.close()

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS bins(id TEXT PRIMARY KEY, name TEXT, location TEXT);
    CREATE TABLE IF NOT EXISTS alerts(bin_id TEXT PRIMARY KEY, reporter_name TEXT, reporter_email TEXT, reported_at INTEGER);
    CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY AUTOINCREMENT, bin_id TEXT, reporter_name TEXT, reporter_email TEXT,
        reported_at INTEGER, cleaned_at INTEGER, worker_name TEXT, worker_email TEXT, photo BLOB, photo_type TEXT);
    """)
    if not c.execute("SELECT 1 FROM bins LIMIT 1").fetchone():
        c.executemany("INSERT INTO bins VALUES(?,?,?)", [(i, n, n) for i, n in BINS])
        if os.environ.get("DEMO_SEED", "1") == "1":   # sample history so the dashboard is not empty
            t = now_ms(); names = ["Aarav Sharma", "Neha Verma", "Rohan Iyer"]
            for k, (b, h, r) in enumerate([("T401", 5, 14), ("C001", 4.5, 22), ("T201", 3.5, 9), ("T301", 3, 18), ("C002", 2.5, 11), ("T401", 2, 16), ("H001", 1.5, 8), ("C001", 1, 25)]):
                at = int(t - h * 3600000); nm = names[k % 3]
                c.execute("INSERT INTO history(bin_id,reporter_name,reporter_email,reported_at,cleaned_at,worker_name,worker_email) VALUES(?,?,?,?,?,?,?)",
                          (b, nm, nm.split()[0].lower() + "@sample.local", at, at + r * 60000, "Ramesh Kumar", DEMO["worker"][1]))
    c.commit(); c.close()
init_db()

def user(): return session.get("u")
def need(*roles):
    u = user()
    if not u: return jsonify(error="Please sign in."), 401
    if roles and u["role"] not in roles: return jsonify(error="Not allowed for your role."), 403
    return None

@app.post("/api/login")
def login():
    j = request.get_json(silent=True) or {}
    if j.get("demo") in DEMO:
        n, e = DEMO[j["demo"]]; session["u"] = {"name": n, "email": e, "role": j["demo"]}
    else:
        n, e = str(j.get("name", "")).strip()[:80], str(j.get("email", "")).strip().lower()[:120]
        if not n or not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e): return jsonify(error="Enter your name and a valid email."), 400
        if ALLOWED_DOMAIN and not e.endswith("@" + ALLOWED_DOMAIN): return jsonify(error="Please use your campus email (@%s)." % ALLOWED_DOMAIN), 403
        session["u"] = {"name": n, "email": e, "role": "student"}
    return jsonify(user=session["u"])

@app.post("/api/logout")
def logout(): session.clear(); return jsonify(ok=True)

@app.get("/api/me")
def me(): return jsonify(user=user())

@app.get("/api/state")
def state():
    r = need()
    if r: return r
    u = user(); d = db(); ds = day_start_ms()
    bins = [dict(b) for b in d.execute("SELECT id,name FROM bins ORDER BY id")]
    mine = d.execute("SELECT (SELECT COUNT(*) FROM alerts WHERE reporter_email=? AND reported_at>=?)+(SELECT COUNT(*) FROM history WHERE reporter_email=? AND reported_at>=?)",
                     (u["email"], ds, u["email"], ds)).fetchone()[0]
    opens = [dict(a) for a in d.execute("SELECT bin_id,reporter_name,reporter_email,reported_at FROM alerts ORDER BY reported_at DESC")]
    out = {"now": now_ms(), "bins": bins, "my_today": mine, "limit": LIMIT, "open_bins": [a["bin_id"] for a in opens]}
    if u["role"] in ("worker", "supervisor"):
        hist = [dict(h) for h in d.execute("SELECT id,bin_id,reporter_name,reported_at,cleaned_at,worker_name,(photo IS NOT NULL) AS has_photo FROM history ORDER BY cleaned_at DESC LIMIT 30")]
        done = d.execute("SELECT COUNT(*) FROM history WHERE cleaned_at>=?", (ds,)).fetchone()[0]
        avg = d.execute("SELECT AVG(cleaned_at-reported_at) FROM (SELECT * FROM history ORDER BY cleaned_at DESC LIMIT 30)").fetchone()[0]
        out.update(open=opens, history=hist, stats={"open": len(opens), "cleaned_today": done, "avg_ms": avg or 0})
    return jsonify(out)

@app.post("/api/report")
def report():
    r = need()
    if r: return r
    u = user(); b = str((request.get_json(silent=True) or {}).get("bin", "")).strip().upper(); d = db()
    if not d.execute("SELECT 1 FROM bins WHERE id=?", (b,)).fetchone(): return jsonify(error="Unknown bin."), 404
    ds = day_start_ms()
    n = d.execute("SELECT (SELECT COUNT(*) FROM alerts WHERE reporter_email=? AND reported_at>=?)+(SELECT COUNT(*) FROM history WHERE reporter_email=? AND reported_at>=?)",
                  (u["email"], ds, u["email"], ds)).fetchone()[0]
    if n >= LIMIT: return jsonify(error="Daily limit of %d reports reached." % LIMIT), 429
    try:
        d.execute("INSERT INTO alerts VALUES(?,?,?,?)", (b, u["name"], u["email"], now_ms())); d.commit()
    except sqlite3.IntegrityError:
        return jsonify(error="This bin has already been reported. Cleaning is pending."), 409
    return jsonify(ok=True)

@app.post("/api/clean")
def clean():
    r = need("worker")
    if r: return r
    u = user(); j = request.get_json(silent=True) or {}; b = str(j.get("bin", "")).upper()
    m = re.match(r"^data:image/(jpeg|png);base64,(.+)$", j.get("photo", ""), re.S)
    if not m: return jsonify(error="A camera photo is required."), 400
    try: raw = base64.b64decode(m.group(2), validate=False)
    except Exception: return jsonify(error="Bad photo."), 400
    if len(raw) > 1_500_000: return jsonify(error="Photo is too large."), 400
    d = db(); a = d.execute("SELECT * FROM alerts WHERE bin_id=?", (b,)).fetchone()
    if not a: return jsonify(error="No open alert for this bin (maybe already cleaned)."), 409
    d.execute("INSERT INTO history(bin_id,reporter_name,reporter_email,reported_at,cleaned_at,worker_name,worker_email,photo,photo_type) VALUES(?,?,?,?,?,?,?,?,?)",
              (b, a["reporter_name"], a["reporter_email"], a["reported_at"], now_ms(), u["name"], u["email"], raw, "image/" + m.group(1)))
    d.execute("DELETE FROM alerts WHERE bin_id=?", (b,)); d.commit()
    return jsonify(ok=True)

@app.get("/api/photo/<int:hid>")
def photo(hid):
    r = need("worker", "supervisor")
    if r: return r
    row = db().execute("SELECT photo,photo_type FROM history WHERE id=?", (hid,)).fetchone()
    if not row or not row["photo"]: return ("", 404)
    return Response(row["photo"], mimetype=row["photo_type"] or "image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

@app.get("/qr/<bid>.png")
def qr(bid):
    import qrcode
    from PIL import Image, ImageDraw, ImageFont
    bid = bid.upper(); row = db().execute("SELECT name FROM bins WHERE id=?", (bid,)).fetchone()
    if not row: return ("", 404)
    url = "%s/?bin=%s" % (PUBLIC_URL or request.host_url.rstrip("/"), bid)
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=10, border=2); q.add_data(url); q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    def font(sz, bold=False):
        for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf" % ("-Bold" if bold else ""), "arialbd.ttf" if bold else "arial.ttf"):
            try: return ImageFont.truetype(p, sz)
            except Exception: pass
        try: return ImageFont.load_default(size=sz)
        except TypeError: return ImageFont.load_default()
    W, H = max(img.width + 80, 520), img.height + 230
    out = Image.new("RGB", (W, H), "white"); dr = ImageDraw.Draw(out)
    def ctr(t, y, f): dr.text(((W - dr.textlength(t, font=f)) / 2, y), t, font=f, fill="black")
    ctr("BIN FULL?", 18, font(40, True)); ctr("Scan to report", 70, font(26))
    out.paste(img, ((W - img.width) // 2, 112)); y = 112 + img.height + 8
    ctr("Bin ID: " + bid, y, font(32, True)); ctr(row["name"], y + 44, font(22))
    dr.rectangle([3, 3, W - 4, H - 4], outline="black", width=3)
    buf = io.BytesIO(); out.save(buf, format="PNG")
    return Response(buf.getvalue(), mimetype="image/png")

@app.get("/")
def index(): return app.send_static_file("index.html")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
