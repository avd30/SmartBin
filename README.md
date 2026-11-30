# Campus Bin Alert (working web app)

Flask + SQLite site. Students report overflowing bins by QR, cleaning workers get live alerts and close them with a camera photo, and the supervisor sees a live dashboard with response times.

## Run it on your laptop (2 minutes)
```
pip install -r requirements.txt
python app.py
```
Open http://localhost:5000. Use the three demo buttons on the login page (Student, Cleaning worker, Supervisor). Open the site in two windows, or on your phone using http://YOUR-LAPTOP-IP:5000 on the same Wi-Fi, to watch an alert travel from student to worker to supervisor.
Note: phone browsers only allow the live camera on https. On plain http the "Take photo" step falls back to the phone's camera app, which also works.

## Put it online so faculty can open a link (free)
Any host that runs Python works. Two easy ones:

Render (render.com):
1. Put this folder in a GitHub repository.
2. Render > New > Web Service > pick the repo.
3. Build command: `pip install -r requirements.txt`   Start command: `gunicorn app:app`
4. Add an environment variable SECRET_KEY with any long random text.
5. Deploy. You get an https link. Free instances sleep when idle (the first open can take about a minute) and the database may reset on restart, which is fine for a demo.

PythonAnywhere (pythonanywhere.com): upload the folder, create a Flask web app pointing at `app.py`, install the requirements in a console, and reload. Its disk is persistent, so data survives restarts.
Free tier terms change, so check the host's current limits.

## Settings (environment variables)
- SECRET_KEY      long random text (required in production)
- ALLOWED_DOMAIN  campus email domain, e.g. college.edu. Empty means any email is accepted (demo).
- DAILY_LIMIT     reports per student per day (default 5)
- DEMO_SEED       1 adds sample history on first run, 0 starts empty (default 1)
- DB_PATH         database file path (default binalert.db)
- TZ_OFFSET_MIN   minutes ahead of UTC for "today" (default 330, India)

## Roles
- Student: any email sign-in. Can report only.
- Worker and Supervisor: demo buttons only in this version. See "Before a real rollout".

## QR labels
Sign in as Supervisor > QR labels > Print. Each QR opens the site with that bin selected. Edit the bin list in `BINS` at the top of `app.py` (delete binalert.db afterwards so it re-seeds).

## Before a real rollout (what this demo does not do)
- Sign-in has no password or Google verification: anyone can type any email, and the demo buttons give staff access to anyone. Replace with Google login restricted to the campus domain, and a real list of worker and supervisor emails.
- Photos are stored in the database. A Google Drive upload can be added later.
- Alerts reach staff by the page refreshing every 3 seconds, with a banner, beep and vibration. Real push notifications need a service such as Firebase Cloud Messaging or a Telegram bot.
