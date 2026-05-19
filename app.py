from flask import Flask, render_template, request, jsonify, redirect, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
import requests
from datetime import datetime, timedelta
import re
import json
import os
import uuid
import base64
from dotenv import load_dotenv
load_dotenv()

# Google OAuth
from authlib.integrations.flask_client import OAuth

# ──────────────────────────────────────────
#   MONGODB CONNECTION
# ──────────────────────────────────────────
from pymongo import MongoClient

MONGO_URI = os.environ.get("MONGO_URI", "")
mongo_client = MongoClient(MONGO_URI)
db = mongo_client["smarthealthdb"]

users_col     = db["users"]
history_col   = db["history"]
community_col = db["community"]

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)
app.secret_key = os.environ.get("SECRET_KEY", "supersecretkey")

# ──────────────────────────────────────────
#   GOOGLE OAUTH SETUP
# ──────────────────────────────────────────
oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id=os.environ.get("GOOGLE_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET"),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

# ──────────────────────────────────────────
#   GROQ API HELPER
# ──────────────────────────────────────────
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

def call_groq(prompt, system="You are a helpful assistant.", max_tokens=1500):
    if not GROQ_API_KEY:
        return "⚠️ GROQ_API_KEY not set in .env file."
    try:
        response = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": "llama-3.3-70b-versatile",
                "max_tokens": max_tokens,
                "temperature": 0.7,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user",   "content": prompt}
                ]
            },
            timeout=60
        )
        data = response.json()
        if "choices" in data and len(data["choices"]) > 0:
            return data["choices"][0]["message"]["content"].strip()
        elif "error" in data:
            return f"⚠️ API Error: {data['error'].get('message', 'Unknown error')}"
        return "⚠️ No response from Groq."
    except Exception as e:
        print("Groq API Error:", e)
        return "⚠️ Could not connect to Groq API. Please check your API key."

# ──────────────────────────────────────────
#   LANGUAGE DETECTION HELPER
# ──────────────────────────────────────────
def detect_language(text):
    """
    Returns: 'hindi' | 'hinglish' | 'english' | 'other'
    Logic:
      - If Devanagari characters found → 'hindi'
      - If only Latin script (a-zA-Z) AND contains common Hindi/Urdu Roman words → 'hinglish'
      - Otherwise → 'english'
    """
    # Check for Devanagari Unicode block (Hindi script)
    devanagari = re.search(r'[\u0900-\u097F]', text)
    if devanagari:
        return 'hindi'

    # Common Hinglish marker words (Roman-script Hindi/Urdu words)
    hinglish_markers = [
        'mujhe', 'mera', 'meri', 'mere', 'mein', 'hai', 'hain', 'ho', 'hua', 'hui',
        'kya', 'kyun', 'kaise', 'kab', 'kahan', 'kaun', 'kitna', 'kitni',
        'nahi', 'nhi', 'nahin', 'nahi', 'mat', 'aur', 'ya', 'lekin', 'par',
        'toh', 'tou', 'bhi', 'sirf', 'bahut', 'thoda', 'zyada', 'kam',
        'dard', 'bukhar', 'sar', 'pet', 'khana', 'pani', 'neend', 'taklif',
        'ho raha', 'ho rahi', 'lag raha', 'lag rahi', 'kar', 'karo', 'karna',
        'seedha', 'achha', 'acha', 'theek', 'theek', 'thik', 'bilkul',
        'doctor', 'dawai', 'dawa', 'medicine', 'sir', 'neck', 'body',
        'abhi', 'kal', 'aaj', 'parso', 'subah', 'shaam', 'raat',
        'bohot', 'bahot', 'bht', 'nhi', 'plz', 'pls',
        'mujko', 'humko', 'humein', 'unhe', 'unko', 'usse', 'usko',
        'woh', 'wo', 'yeh', 'ye', 'iska', 'uska', 'inhe', 'kuch', 'sab',
        'raha hoon', 'rahi hoon', 'hota hai', 'hoti hai'
    ]

    text_lower = text.lower()
    for marker in hinglish_markers:
        if marker in text_lower:
            return 'hinglish'

    return 'english'


# ──────────────────────────────────────────
#   MONGODB-BASED STORAGE FUNCTIONS
# ──────────────────────────────────────────

def get_users():
    users = {}
    for doc in users_col.find():
        username = doc["_id"]
        doc_copy = dict(doc)
        doc_copy.pop("_id")
        users[username] = doc_copy
    return users

def save_users(users_dict):
    for username, data in users_dict.items():
        users_col.update_one(
            {"_id": username},
            {"$set": data},
            upsert=True
        )

def save_single_user(username, data):
    users_col.update_one(
        {"_id": username},
        {"$set": data},
        upsert=True
    )

def get_single_user(username):
    doc = users_col.find_one({"_id": username})
    if doc:
        doc.pop("_id")
        return doc
    return None

def get_history():
    history = {}
    for doc in history_col.find():
        uid = doc["_id"]
        history[uid] = doc.get("messages", [])
    return history

def save_history(history_dict):
    for uid, messages in history_dict.items():
        history_col.update_one(
            {"_id": uid},
            {"$set": {"messages": messages}},
            upsert=True
        )

def get_community():
    doc = community_col.find_one({"_id": "main"})
    if doc:
        doc.pop("_id")
        return doc

    default = {
        "posts": [
            {
                "id": "post_1001",
                "author": "Priya S.",
                "topic": "menstrual",
                "text": "Tracking my cycle for 3 months now and honestly it has changed my life! I finally understand my energy patterns and can plan my workouts accordingly. Has anyone else noticed major mood shifts in the luteal phase? 🌙",
                "time": "2h ago",
                "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
                "reactions": {"❤️": 14, "👍": 8, "💡": 5},
                "reactor_ids": {},
                "comments": [
                    {"author": "Neha R.", "text": "Yes! The luteal phase is so real. Journaling has really helped me.", "time": "1h ago", "likes": 4, "liked": False},
                    {"author": "Aryan K.", "text": "From a fitness perspective, lighter workouts like yoga help a lot during that phase.", "time": "45m ago", "likes": 2, "liked": False}
                ]
            },
            {
                "id": "post_1002",
                "author": "Aryan K.",
                "topic": "fitness",
                "text": "Quick morning routine that changed everything for me:\n\n☀️ 5 min deep breathing\n💧 Drink 500ml water first\n🏃 20 min walk or jog\n🧘 10 min stretch\n\nConsistency > Intensity every single time. Who else has a morning ritual?",
                "time": "4h ago",
                "timestamp": (datetime.now() - timedelta(hours=4)).isoformat(),
                "reactions": {"❤️": 22, "👍": 17, "💡": 9},
                "reactor_ids": {},
                "comments": [
                    {"author": "Rohan M.", "text": "The water first thing is underrated! My skin cleared up after I started doing that.", "time": "3h ago", "likes": 7, "liked": False}
                ]
            }
        ]
    }
    save_community(default)
    return default

def save_community(data):
    community_col.update_one(
        {"_id": "main"},
        {"$set": data},
        upsert=True
    )

def get_community_stats(community_data, users_data):
    posts          = community_data.get("posts", [])
    total_comments = sum(len(p.get("comments", [])) for p in posts)
    topic_counts   = {}
    for p in posts:
        t = p.get("topic", "general")
        topic_counts[t] = topic_counts.get(t, 0) + 1
    return {
        "total_posts"   : len(posts),
        "total_members" : len(users_data) + 4,
        "total_comments": total_comments,
        "topic_counts"  : topic_counts
    }

def format_time(iso_str):
    try:
        dt   = datetime.fromisoformat(iso_str)
        diff = datetime.now() - dt
        secs = int(diff.total_seconds())
        if secs < 60:    return "just now"
        if secs < 3600:  return f"{secs//60}m ago"
        if secs < 86400: return f"{secs//3600}h ago"
        return f"{secs//86400}d ago"
    except:
        return "recently"

# ──────────────────────────────────────────
#   PING
# ──────────────────────────────────────────
@app.route("/ping")
def ping():
    return "ok", 200

# ──────────────────────────────────────────
#   OFFLINE
# ──────────────────────────────────────────
@app.route("/offline")
def offline():
    return render_template("offline.html")

# ──────────────────────────────────────────
#   SERVICE WORKER
# ──────────────────────────────────────────
@app.route('/sw.js')
def sw():
    return app.send_static_file('sw.js')

# ──────────────────────────────────────────
#   HOME
# ──────────────────────────────────────────
@app.route("/")
def home():
    if "user" not in session: return redirect("/login")
    return render_template("index.html")

# ──────────────────────────────────────────
#   DASHBOARD
# ──────────────────────────────────────────
@app.route("/dashboard")
def dashboard():
    if "user" not in session: return redirect("/login")
    users = get_users()
    now   = datetime.now()
    return render_template("dashboard.html",
        user=session["user"], user_count=len(users),
        date=now.strftime("%d %B %Y"), day=now.strftime("%A"),
        time=now.strftime("%I:%M %p"))

# ──────────────────────────────────────────
#   REGISTER
# ──────────────────────────────────────────
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        first_name = request.form.get("first_name", "").strip()
        last_name  = request.form.get("last_name",  "").strip()
        email      = request.form.get("email",      "").strip()
        phone      = request.form.get("phone",      "").strip()
        dob        = request.form.get("dob",        "").strip()
        username   = request.form.get("username",   "").strip()
        password   = request.form.get("password",   "")
        confirm    = request.form.get("confirm_password", "")

        if not first_name or not username or not password:
            flash("First name, username and password are required.")
            return redirect("/register")
        if password != confirm:
            flash("Passwords do not match.")
            return redirect("/register")
        if len(password) < 6:
            flash("Password must be at least 6 characters.")
            return redirect("/register")

        if users_col.find_one({"_id": username}):
            flash("Username already taken. Please choose another.")
            return redirect("/register")
        if email:
            if users_col.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}):
                flash("This email is already registered. Please sign in.")
                return redirect("/login")

        new_user = {
            "password"   : generate_password_hash(password),
            "name"       : f"{first_name} {last_name}".strip(),
            "first_name" : first_name, "last_name": last_name,
            "email"      : email, "phone": phone, "dob": dob,
            "age"        : "", "gender": "Not specified",
            "blood_group": "", "height": "", "weight": "",
            "auth_type"  : "manual",
            "profile_pic": ""
        }
        users_col.insert_one({"_id": username, **new_user})
        flash("Account created! Please log in.")
        return redirect("/login")
    return render_template("register.html")

# ──────────────────────────────────────────
#   LOGIN
# ──────────────────────────────────────────
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if not username or not password:
            flash("Please enter both username and password.")
            return redirect("/login")

        user_doc = get_single_user(username)
        if user_doc and check_password_hash(user_doc["password"], password):
            session["user"] = username
            return redirect("/dashboard")
        else:
            flash("Invalid username or password.")
            return redirect("/login")
    return render_template("login.html")

# ──────────────────────────────────────────
#   GOOGLE LOGIN
# ──────────────────────────────────────────
@app.route("/google-login")
def google_login():
    proto = request.headers.get("X-Forwarded-Proto", request.scheme)
    host  = request.headers.get("X-Forwarded-Host", request.host)

    if "127.0.0.1" in host or "localhost" in host:
        redirect_uri = "http://127.0.0.1:5000/callback"
    else:
        redirect_uri = f"{proto}://{host}/callback"

    session['oauth_redirect_uri'] = redirect_uri
    return google.authorize_redirect(redirect_uri)

# ──────────────────────────────────────────
#   GOOGLE CALLBACK
# ──────────────────────────────────────────
@app.route("/callback")
def google_callback():
    try:
        token     = google.authorize_access_token()
        user_info = token.get("userinfo")
        if not user_info:
            resp      = google.get('https://openidconnect.googleapis.com/v1/userinfo')
            user_info = resp.json()
        if not user_info or not user_info.get("email"):
            flash("Google login failed. Please try again.")
            return redirect("/login")
    except Exception as e:
        flash(f"Google login error: {str(e)[:120]}")
        return redirect("/login")

    email         = user_info.get("email", "")
    first_name    = user_info.get("given_name", "")
    last_name     = user_info.get("family_name", "")
    name          = user_info.get("name", email)
    picture       = user_info.get("picture", "")
    base_username = re.sub(r'[^a-zA-Z0-9_]', '', email.split("@")[0])
    username      = base_username

    existing = users_col.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}})
    if existing:
        session["user"] = existing["_id"]
        return redirect("/dashboard")

    counter = 1
    while users_col.find_one({"_id": username}):
        username = f"{base_username}{counter}"
        counter += 1

    new_user = {
        "password"   : generate_password_hash(os.urandom(24).hex()),
        "name"       : name, "first_name": first_name, "last_name": last_name,
        "email"      : email, "phone": "", "dob": "", "age": "",
        "gender"     : "Not specified", "blood_group": "", "height": "", "weight": "",
        "picture"    : picture, "auth_type": "google", "profile_pic": picture
    }
    users_col.insert_one({"_id": username, **new_user})
    session["user"] = username
    flash(f"Welcome {first_name}! Your account has been created via Google.")
    return redirect("/dashboard")

# ──────────────────────────────────────────
#   LOGOUT
# ──────────────────────────────────────────
@app.route("/logout")
def logout():
    session.pop("user", None)
    return redirect("/login")

# ──────────────────────────────────────────
#   NEARBY
# ──────────────────────────────────────────
@app.route("/nearby")
def nearby():
    if "user" not in session: return redirect("/login")
    return render_template("nearby.html")

@app.route("/hospital")
def hospital():
    if "user" not in session: return redirect("/login")
    return redirect("/nearby")

@app.route("/clinic")
def clinic():
    if "user" not in session: return redirect("/login")
    return redirect("/nearby?tab=clinic")

@app.route("/pharmacy")
def pharmacy():
    if "user" not in session: return redirect("/login")
    return redirect("/nearby?tab=pharmacy")

@app.route("/lab")
def lab():
    if "user" not in session: return redirect("/login")
    return redirect("/nearby?tab=lab")

# ──────────────────────────────────────────
#   ABOUT
# ──────────────────────────────────────────
@app.route("/about")
def about():
    if "user" not in session: return redirect("/login")
    return render_template("about.html")

# ──────────────────────────────────────────
#   COMMUNITY PAGE
# ──────────────────────────────────────────
@app.route("/community")
def community():
    if "user" not in session: return redirect("/login")
    return render_template("community.html")

# ──────────────────────────────────────────
#   COMMUNITY API — GET ALL POSTS
# ──────────────────────────────────────────
@app.route("/community-posts")
def community_posts():
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401

    me        = session["user"]
    community = get_community()
    users     = get_users()
    posts     = community.get("posts", [])

    result = []
    for p in posts:
        post_copy = dict(p)
        post_copy["time"] = format_time(p.get("timestamp", ""))
        reactor_ids  = p.get("reactor_ids", {})
        my_reactions = {}
        for emoji, reactors in reactor_ids.items():
            if me in reactors:
                my_reactions[emoji] = True
        post_copy["my_reactions"] = my_reactions
        post_copy.pop("reactor_ids", None)
        result.append(post_copy)

    stats = get_community_stats(community, users)
    return jsonify({"posts": result, "stats": stats})

# ──────────────────────────────────────────
#   COMMUNITY API — CREATE POST
# ──────────────────────────────────────────
@app.route("/community-post", methods=["POST"])
def community_post():
    if "user" not in session:
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    data  = request.get_json()
    text  = (data.get("text") or "").strip()
    topic = data.get("topic", "general")

    if not text:
        return jsonify({"status": "error", "message": "Post cannot be empty"})
    if len(text) > 500:
        return jsonify({"status": "error", "message": "Post too long (max 500 chars)"})

    me        = session["user"]
    community = get_community()
    users     = get_users()

    now      = datetime.now()
    new_post = {
        "id"          : f"post_{uuid.uuid4().hex[:12]}",
        "author"      : me,
        "topic"       : topic,
        "text"        : text,
        "time"        : "just now",
        "timestamp"   : now.isoformat(),
        "reactions"   : {"❤️": 0, "👍": 0, "💡": 0},
        "reactor_ids" : {"❤️": [], "👍": [], "💡": []},
        "comments"    : []
    }

    community["posts"].insert(0, new_post)
    save_community(community)

    post_resp = dict(new_post)
    post_resp.pop("reactor_ids", None)
    post_resp["my_reactions"] = {}

    stats = get_community_stats(community, users)
    return jsonify({"status": "ok", "post": post_resp, "stats": stats})

# ──────────────────────────────────────────
#   COMMUNITY API — REACT TO POST
# ──────────────────────────────────────────
@app.route("/community-react", methods=["POST"])
def community_react():
    if "user" not in session:
        return jsonify({"status": "error"}), 401

    data    = request.get_json()
    post_id = data.get("post_id")
    emoji   = data.get("emoji")

    if emoji not in ["❤️", "👍", "💡"]:
        return jsonify({"status": "error", "message": "Invalid emoji"})

    me        = session["user"]
    community = get_community()
    posts     = community.get("posts", [])

    post = next((p for p in posts if p["id"] == post_id), None)
    if not post:
        return jsonify({"status": "error", "message": "Post not found"})

    if "reactor_ids" not in post:
        post["reactor_ids"] = {"❤️": [], "👍": [], "💡": []}
    if emoji not in post["reactor_ids"]:
        post["reactor_ids"][emoji] = []

    reactors = post["reactor_ids"][emoji]
    reacted  = me in reactors

    if reacted:
        reactors.remove(me)
        post["reactions"][emoji] = max(0, post["reactions"].get(emoji, 1) - 1)
    else:
        reactors.append(me)
        post["reactions"][emoji] = post["reactions"].get(emoji, 0) + 1

    save_community(community)
    return jsonify({
        "status" : "ok",
        "count"  : post["reactions"][emoji],
        "reacted": not reacted
    })

# ──────────────────────────────────────────
#   COMMUNITY API — ADD COMMENT
# ──────────────────────────────────────────
@app.route("/community-comment", methods=["POST"])
def community_comment():
    if "user" not in session:
        return jsonify({"status": "error"}), 401

    data    = request.get_json()
    post_id = data.get("post_id")
    text    = (data.get("text") or "").strip()

    if not text:
        return jsonify({"status": "error", "message": "Comment cannot be empty"})
    if len(text) > 300:
        return jsonify({"status": "error", "message": "Comment too long"})

    me        = session["user"]
    community = get_community()
    posts     = community.get("posts", [])

    post = next((p for p in posts if p["id"] == post_id), None)
    if not post:
        return jsonify({"status": "error", "message": "Post not found"})

    new_comment = {
        "author"   : me,
        "text"     : text,
        "time"     : "just now",
        "timestamp": datetime.now().isoformat(),
        "likes"    : 0,
        "liked"    : False
    }

    if "comments" not in post:
        post["comments"] = []
    post["comments"].append(new_comment)
    comment_index = len(post["comments"]) - 1

    save_community(community)
    return jsonify({
        "status"       : "ok",
        "comment"      : new_comment,
        "comment_index": comment_index
    })

# ──────────────────────────────────────────
#   COMMUNITY API — DELETE POST
# ──────────────────────────────────────────
@app.route("/community-delete", methods=["POST"])
def community_delete():
    if "user" not in session:
        return jsonify({"status": "error"}), 401

    data    = request.get_json()
    post_id = data.get("post_id")
    me      = session["user"]

    community = get_community()
    posts     = community.get("posts", [])

    post = next((p for p in posts if p["id"] == post_id), None)
    if not post:
        return jsonify({"status": "error", "message": "Post not found"})
    if post["author"] != me:
        return jsonify({"status": "error", "message": "You can only delete your own posts"})

    community["posts"] = [p for p in posts if p["id"] != post_id]
    save_community(community)

    users = get_users()
    stats = get_community_stats(community, users)
    return jsonify({"status": "ok", "stats": stats})

# ──────────────────────────────────────────
#   BMI
# ──────────────────────────────────────────
@app.route("/bmi", methods=["GET"])
def bmi_page():
    if "user" not in session: return redirect("/login")
    return render_template("bmi.html")

@app.route("/bmi", methods=["POST"])
def bmi_api():
    data = request.get_json()
    try:
        height = float(data["height"]) / 100
        weight = float(data["weight"])
        bmi    = round(weight / (height * height), 2)
        if bmi < 18.5:  status = "Underweight"
        elif bmi < 25:  status = "Normal"
        elif bmi < 30:  status = "Overweight"
        else:           status = "Obese"
        return jsonify({"bmi": bmi, "status": status})
    except Exception:
        return jsonify({"bmi": 0, "status": "Invalid Input"})

# ──────────────────────────────────────────
#   MENSTRUAL TRACKER
# ──────────────────────────────────────────
@app.route("/menstrual", methods=["GET", "POST"])
def menstrual():
    if "user" not in session: return redirect("/login")
    data = {
        "last_period": "", "cycle_length": 28, "period_duration": 5,
        "next_period": "", "ovulation": "", "fertile_start": "",
        "fertile_end": "", "due_date": "", "days_until_next": "",
        "pregnancy_chance": 0, "pms_warning": False,
        "days_until_pms": "", "current_phase": "",
    }
    if request.method == "POST":
        try:
            last_period_str = request.form["last_period"]
            cycle_length    = max(21, min(45, int(request.form.get("cycle_length", 28))))
            period_duration = max(2,  min(10, int(request.form.get("period_duration", 5))))
            last_date       = datetime.strptime(last_period_str, "%Y-%m-%d")
            today           = datetime.today().replace(hour=0, minute=0, second=0, microsecond=0)
            next_period     = last_date + timedelta(days=cycle_length)
            ovulation       = last_date + timedelta(days=cycle_length - 14)
            fertile_start   = ovulation - timedelta(days=5)
            fertile_end     = ovulation + timedelta(days=1)
            due_date        = last_date + timedelta(days=280)
            days_until      = max((next_period - today).days, 0)

            if fertile_start <= today <= fertile_end:   pregnancy_chance = 85
            elif abs((today - ovulation).days) <= 2:    pregnancy_chance = 60
            elif abs((today - ovulation).days) <= 4:    pregnancy_chance = 30
            else:                                        pregnancy_chance = 5

            pms_start      = next_period - timedelta(days=10)
            pms_warning    = pms_start <= today <= next_period
            days_until_pms = max((pms_start - today).days, 0) if not pms_warning else 0

            days_into_cycle = (today - last_date).days % cycle_length
            if days_into_cycle < period_duration:             current_phase = "menstrual"
            elif days_into_cycle < cycle_length - 14 - 5:    current_phase = "follicular"
            elif days_into_cycle <= cycle_length - 14 + 1:   current_phase = "ovulation"
            else:                                              current_phase = "luteal"

            data = {
                "last_period": last_period_str, "cycle_length": cycle_length,
                "period_duration": period_duration,
                "next_period": next_period.strftime("%Y-%m-%d"),
                "ovulation": ovulation.strftime("%Y-%m-%d"),
                "fertile_start": fertile_start.strftime("%Y-%m-%d"),
                "fertile_end": fertile_end.strftime("%Y-%m-%d"),
                "due_date": due_date.strftime("%Y-%m-%d"),
                "days_until_next": days_until, "pregnancy_chance": pregnancy_chance,
                "pms_warning": pms_warning, "days_until_pms": days_until_pms,
                "current_phase": current_phase,
            }
        except Exception as e:
            print("Menstrual error:", e)
            flash("Invalid input. Please check the dates and values entered.")
    return render_template("menstrual.html", data=data)

# ──────────────────────────────────────────
#   PROFILE
# ──────────────────────────────────────────
@app.route("/profile", methods=["GET", "POST"])
def profile():
    if "user" not in session: return redirect("/login")
    username = session["user"]

    user_doc = get_single_user(username)
    if not user_doc:
        session.pop("user", None)
        return redirect("/login")

    if request.method == "POST":
        first_name  = request.form.get("first_name",  "").strip()
        last_name   = request.form.get("last_name",   "").strip()
        email       = request.form.get("email",       "").strip()
        phone       = request.form.get("phone",       "").strip()
        dob         = request.form.get("dob",         "").strip()
        gender      = request.form.get("gender",      "Not specified")
        blood_group = request.form.get("blood_group", "")
        height      = request.form.get("height",      "").strip()
        weight      = request.form.get("weight",      "").strip()

        age = user_doc.get("age", "")
        if dob:
            try:
                birth = datetime.strptime(dob, "%Y-%m-%d")
                age   = str((datetime.today() - birth).days // 365)
            except: pass

        profile_pic = user_doc.get("profile_pic", "")
        pic_data    = request.form.get("profile_pic_data", "").strip()
        if pic_data and pic_data.startswith("data:image"):
            if len(pic_data) < 2_800_000:
                profile_pic = pic_data

        updated_data = {
            "first_name": first_name, "last_name": last_name,
            "name": f"{first_name} {last_name}".strip(),
            "email": email, "phone": phone, "dob": dob, "age": age,
            "gender": gender, "blood_group": blood_group,
            "height": height, "weight": weight,
            "profile_pic": profile_pic
        }
        save_single_user(username, updated_data)
        flash("Profile updated successfully!", "success")
        return redirect("/profile")

    u = user_doc
    class UserObj: pass
    user             = UserObj()
    user.name        = u.get("name",        username)
    user.first_name  = u.get("first_name",  u.get("name", username))
    user.last_name   = u.get("last_name",   "")
    user.email       = u.get("email",       "")
    user.phone       = u.get("phone",       "")
    user.dob         = u.get("dob",         "")
    user.age         = u.get("age",         "")
    user.gender      = u.get("gender",      "Not specified")
    user.blood_group = u.get("blood_group", "")
    user.height      = u.get("height",      "")
    user.weight      = u.get("weight",      "")
    user.picture     = u.get("picture",     "")
    user.profile_pic = u.get("profile_pic", u.get("picture", ""))
    user.auth_type   = u.get("auth_type",   "manual")
    return render_template("profile.html", user=user)

# ──────────────────────────────────────────
#   CHAT PAGE
# ──────────────────────────────────────────
@app.route("/chat")
def chat_page():
    if "user" not in session: return redirect("/login")
    return render_template("chat.html")

# ──────────────────────────────────────────
#   CHAT API  ← LANGUAGE FIX HERE
# ──────────────────────────────────────────
@app.route("/chat-api", methods=["POST"])
def chat_api():
    if "user" not in session:
        return jsonify({"reply": "Please login first."})

    data         = request.get_json()
    user_message = data.get("message", "").strip()

    if not user_message:
        return jsonify({"reply": "Please describe your symptoms."})

    emergency_keywords = [
        "chest pain", "heart attack", "stroke", "difficulty breathing",
        "not breathing", "unconscious", "seizure", "severe bleeding",
        "suicide", "overdose", "poisoning", "can't breathe", "cannot breathe",
        "dying", "heart pain", "stopped breathing"
    ]
    for word in emergency_keywords:
        if word in user_message.lower():
            return jsonify({
                "reply": (
                    "🚨 **EMERGENCY ALERT**\n\n"
                    "This sounds like a **medical emergency**.\n\n"
                    "📞 **Call immediately:**\n"
                    "- 🚑 **112** — National Emergency\n"
                    "- 🏥 **108** — Ambulance Service\n"
                    "- 💊 **104** — Health Helpline\n\n"
                    "⚠️ Do NOT delay — get professional help right away.\n"
                    "Stay calm, keep the person still, and stay on the line with emergency services."
                ),
                "is_emergency": True
            })

    history_doc  = history_col.find_one({"_id": session["user"]})
    user_history = history_doc.get("messages", []) if history_doc else []

    context = ""
    for msg in user_history[-4:]:
        context += f"Patient: {msg['question']}\nDoctor: {msg['answer']}\n\n"

    prompt    = f"{context}Patient: {user_message}\nDoctor:"
    country   = data.get("country", "India")
    allergies = data.get("allergies", "")
    allergy_note = (
        f"IMPORTANT: Patient is allergic to: {allergies}. "
        "Never recommend medicines containing these substances. "
    ) if allergies else ""

    # ── Detect language of user's message ──
    lang = detect_language(user_message)

    # Build language instruction based on detected language
    if lang == 'hindi':
        lang_instruction = (
            "LANGUAGE RULE: The patient wrote in Hindi (Devanagari script). "
            "You MUST reply entirely in Hindi (Devanagari script). Do NOT use English or Roman script."
        )
    elif lang == 'hinglish':
        lang_instruction = (
            "LANGUAGE RULE: The patient wrote in Hinglish (Hindi words typed in Roman/English script). "
            "You MUST reply in ENGLISH ONLY. Do NOT reply in Hindi or Hinglish. "
            "Hinglish input always gets an English response — this is mandatory."
        )
    else:
        # English or any other language → reply in same language
        lang_instruction = (
            "LANGUAGE RULE: Detect the language the patient used and reply in that exact same language. "
            "If English → reply in English. "
            "If any other language (Spanish, French, Arabic, Bengali, Tamil, etc.) → reply in that same language. "
            "Never switch languages unless the patient switches first."
        )

    system = (
        f"You are an expert medical doctor for patients in {country}. "
        f"{lang_instruction} "
        f"{allergy_note}"
        "If patient sends greeting -> greet back in 1 line and ask their health problem. "
        "If patient describes symptoms -> give this exact format: "
        "**🔴 Severity Level**: [Mild / Moderate / Serious] - one line explanation\n\n"
        "**🔍 Possible Causes**\n- cause 1\n- cause 2\n\n"
        "**🏠 Home Remedies**\n- remedy 1\n- remedy 2\n\n"
        f"**💊 Medicines in {country}**\n- **MedicineName** (dosage, frequency, precautions)\n\n"
        "**⚠️ Warning Signs**\n- warning 1\n\n"
        "**👨‍⚕️ When to See a Doctor**\n- condition 1\n\n"
        "**❓ Follow-up Question**: Ask 1 specific follow-up question.\n"
        "Be precise, specific and helpful."
    )

    bot_reply = call_groq(prompt, system=system, max_tokens=1200)

    user_history.append({"question": user_message, "answer": bot_reply})
    user_history = user_history[-20:]
    history_col.update_one(
        {"_id": session["user"]},
        {"$set": {"messages": user_history}},
        upsert=True
    )

    return jsonify({"reply": bot_reply, "is_emergency": False})

# ──────────────────────────────────────────
#   CLEAR CHAT HISTORY
# ──────────────────────────────────────────
@app.route("/clear-history", methods=["POST"])
def clear_history_route():
    if "user" not in session:
        return jsonify({"status": "unauthorized"})
    history_col.update_one(
        {"_id": session["user"]},
        {"$set": {"messages": []}},
        upsert=True
    )
    return jsonify({"status": "cleared"})

# ──────────────────────────────────────────
#   FITNESS
# ──────────────────────────────────────────
@app.route("/fitness", methods=["GET", "POST"])
def fitness():
    if "user" not in session: return redirect("/login")

    result = {
        "diet_plan": "", "goal": "", "weight": "", "height": "",
        "age": "", "gender": "", "activity": "", "diet_pref": ""
    }

    if request.method == "POST":
        age       = request.form.get("age", "")
        weight    = request.form.get("weight", "")
        height    = request.form.get("height", "")
        gender    = request.form.get("gender", "")
        goal      = request.form.get("goal", "")
        activity  = request.form.get("activity", "")
        diet_pref = request.form.get("diet_pref", "")

        prompt = f"""Create a detailed personalized fitness and diet plan for:
- Age: {age} years
- Weight: {weight} kg
- Height: {height} cm
- Gender: {gender}
- Goal: {goal}
- Activity Level: {activity}
- Diet Preference: {diet_pref}

Please provide:
1. Daily Diet Plan (breakfast, lunch, dinner, snacks with Indian food options and portions)
2. Exercise Plan (specific exercises with sets/reps/duration)
3. 7-Day Weekly Schedule
4. Daily Calorie Target
5. Daily Water Intake recommendation
6. 5 Key Tips for reaching the goal

Make it practical and suitable for Indian lifestyle."""

        system = (
            "You are a professional fitness coach and nutritionist specializing in Indian diet and lifestyle. "
            "ALWAYS reply in ENGLISH ONLY. "
            "Give detailed, practical, actionable fitness plans with Indian food options like dal, roti, rice, sabzi, paneer, etc. "
            "Format your response clearly with emojis and proper sections. "
            "Do NOT use markdown like ### or ** in your response. Use plain text with emojis for headings."
        )

        ai_reply = call_groq(prompt, system=system, max_tokens=1500)
        result = {
            "diet_plan": ai_reply, "goal": goal, "weight": weight,
            "height": height, "age": age, "gender": gender,
            "activity": activity, "diet_pref": diet_pref
        }

    return render_template("fitness.html", result=result)

# ──────────────────────────────────────────
#   HEALTH RISK
# ──────────────────────────────────────────
@app.route("/health-risk", methods=["GET", "POST"])
def health_risk():
    if "user" not in session: return redirect("/login")
    result = {"done": False, "diabetes": "", "bp": "", "pcos": "", "heart": "", "overall": ""}

    if request.method == "POST":
        age      = request.form.get("age", "")
        gender   = request.form.get("gender", "")
        weight   = request.form.get("weight", "")
        height   = request.form.get("height", "")
        bp_sys   = request.form.get("bp_systolic", "")
        bp_dia   = request.form.get("bp_diastolic", "")
        sugar    = request.form.get("blood_sugar", "")
        chol     = request.form.get("cholesterol", "")
        smoking  = request.form.get("smoking", "No")
        alcohol  = request.form.get("alcohol", "No")
        exercise = request.form.get("exercise", "")
        family_h = request.form.get("family_history", "")
        stress   = request.form.get("stress", "")
        symptoms = request.form.get("symptoms", "")

        prompt = f"""You are a medical AI. Analyze these patient details and predict health risks.

Patient Details:
- Age: {age}, Gender: {gender}
- Weight: {weight} kg, Height: {height} cm
- Blood Pressure: {bp_sys}/{bp_dia} mmHg
- Blood Sugar (Fasting): {sugar} mg/dL
- Cholesterol: {chol} mg/dL
- Smoking: {smoking}, Alcohol: {alcohol}
- Exercise: {exercise}
- Family History: {family_h}
- Stress Level: {stress}/10
- Current Symptoms: {symptoms}

Give a detailed health risk assessment in this EXACT format:

🩸 DIABETES RISK
Risk Level: [Low/Moderate/High/Very High]
Score: [X/10]
Key Factors: [list 2-3 factors]
Recommendation: [1-2 sentences]

💓 HEART DISEASE RISK
Risk Level: [Low/Moderate/High/Very High]
Score: [X/10]
Key Factors: [list 2-3 factors]
Recommendation: [1-2 sentences]

🫀 BLOOD PRESSURE RISK
Risk Level: [Low/Moderate/High/Very High]
Score: [X/10]
Key Factors: [list 2-3 factors]
Recommendation: [1-2 sentences]

🌸 PCOS RISK (if female, else skip)
Risk Level: [Low/Moderate/High/Not Applicable]
Score: [X/10]
Key Factors: [list 2-3 factors]
Recommendation: [1-2 sentences]

✅ OVERALL HEALTH SCORE
Score: [X/100]
Summary: [2-3 sentences overall health summary]
Top 3 Actions: [list 3 most important things to do]

Be specific, accurate and helpful. Use the actual numbers provided."""

        system = (
            "You are an expert medical AI health risk analyzer. "
            "Always reply in English. "
            "Give precise, data-driven health risk assessments based on the numbers provided. "
            "Be clear about risk levels and actionable recommendations."
        )

        ai_reply = call_groq(prompt, system=system, max_tokens=1500)
        result = {"done": True, "report": ai_reply,
                  "age": age, "gender": gender, "weight": weight, "height": height}

    return render_template("health_risk.html", result=result)

# ──────────────────────────────────────────
#   DRUG INFO ASSISTANT PAGE
# ──────────────────────────────────────────
@app.route("/drug")
def drug():
    if "user" not in session: return redirect("/login")
    return render_template("drug.html")

# ──────────────────────────────────────────
#   DRUG SEARCH API — Groq AI powered
# ──────────────────────────────────────────
@app.route("/drug-search", methods=["POST"])
def drug_search():
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401

    data      = request.get_json()
    drug_name = (data.get("drug") or "").strip()
    if not drug_name:
        return jsonify({"error": "No drug name provided"})

    prompt = f"""You are a medical pharmacist. Provide detailed information about the medicine: "{drug_name}"

Respond ONLY in this exact JSON format (no extra text, no markdown backticks):
{{
  "name": "Full medicine name",
  "generic_name": "Generic/chemical name",
  "category": "Drug class/category",
  "type": "otc or rx",
  "also_known": ["brand1", "brand2", "brand3"],
  "uses": ["use1", "use2", "use3", "use4", "use5"],
  "dosage": [
    {{"group": "Adults", "dose": "Xmg", "freq": "frequency", "max": "max dose"}},
    {{"group": "Children", "dose": "Xmg/kg", "freq": "frequency", "max": "consult doctor"}}
  ],
  "timing": [
    {{"emoji": "🍽️", "title": "When to take", "detail": "detailed instruction"}},
    {{"emoji": "⏰", "title": "Dosing tip", "detail": "important tip"}}
  ],
  "side_effects": {{
    "common": ["effect1", "effect2", "effect3"],
    "serious": ["effect1", "effect2"],
    "rare": ["effect1", "effect2"]
  }},
  "warnings": [
    {{"icon": "⚠️", "text": "<strong>Warning title:</strong> warning detail"}}
  ],
  "interactions": [
    {{"drug": "Drug name", "level": "major", "note": "interaction detail"}},
    {{"drug": "Drug name", "level": "moderate", "note": "interaction detail"}}
  ],
  "storage": ["instruction1", "instruction2", "instruction3"]
}}

If the medicine does not exist, return exactly: {{"error": "not_found"}}
Respond with ONLY the JSON object. No other text."""

    result = call_groq(
        prompt,
        system="You are a medical pharmacist. Respond with valid JSON only. No markdown, no backticks, no extra text whatsoever.",
        max_tokens=1800
    )

    try:
        result = result.strip()
        if "```" in result:
            parts = result.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("json"):
                    part = part[4:].strip()
                if part.startswith("{"):
                    result = part
                    break
        drug_data = json.loads(result)
        return jsonify({"status": "ok", "data": drug_data})
    except Exception as e:
        print("Drug JSON parse error:", e, result[:200])
        return jsonify({"error": "parse_error"})


# ──────────────────────────────────────────
#   DISEASE LIBRARY PAGE
# ──────────────────────────────────────────
@app.route("/disease")
def disease():
    if "user" not in session: return redirect("/login")
    return render_template("disease.html")

# ──────────────────────────────────────────
#   DISEASE SEARCH API — Groq AI powered
# ──────────────────────────────────────────
@app.route("/disease-search", methods=["POST"])
def disease_search():
    if "user" not in session:
        return jsonify({"error": "Unauthorized"}), 401

    data         = request.get_json()
    disease_name = (data.get("disease") or "").strip()
    if not disease_name:
        return jsonify({"error": "No disease name provided"})

    prompt = f"""You are a medical doctor. Provide detailed information about: "{disease_name}"

Respond ONLY in this exact JSON format (no extra text, no markdown backticks):
{{
  "name": "Full disease name",
  "icon": "relevant emoji",
  "category": "Medical category",
  "type": "chronic or acute",
  "severity": "low or moderate or high or critical",
  "severity_pct": 50,
  "also_known": ["alias1", "alias2", "alias3"],
  "overview": "2-3 sentence clear overview of the disease",
  "symptoms": ["symptom1", "symptom2", "symptom3", "symptom4", "symptom5", "symptom6"],
  "causes": ["cause1", "cause2", "cause3", "cause4"],
  "risk_factors": ["factor1", "factor2", "factor3", "factor4"],
  "diagnosis": ["test1", "test2", "test3", "test4"],
  "stages": [
    {{"title": "Stage 1 name", "detail": "description"}},
    {{"title": "Stage 2 name", "detail": "description"}},
    {{"title": "Stage 3 name", "detail": "description"}}
  ],
  "treatment": [
    {{"icon": "💊", "title": "Treatment name", "detail": "detailed treatment description"}},
    {{"icon": "🏃", "title": "Lifestyle", "detail": "lifestyle advice"}},
    {{"icon": "🥗", "title": "Diet", "detail": "diet advice"}}
  ],
  "prevention": ["tip1", "tip2", "tip3", "tip4", "tip5"],
  "complications": ["complication1", "complication2", "complication3", "complication4"],
  "doctors": [
    {{"icon": "🩺", "label": "Specialist type"}},
    {{"icon": "🏥", "label": "Another specialist"}}
  ]
}}

If the disease does not exist, return exactly: {{"error": "not_found"}}
Respond with ONLY the JSON object. No other text."""

    result = call_groq(
        prompt,
        system="You are a medical doctor. Respond with valid JSON only. No markdown, no backticks, no extra text whatsoever.",
        max_tokens=1800
    )

    try:
        result = result.strip()
        if "```" in result:
            parts = result.split("```")
            for part in parts:
                part = part.strip()
                if part.startswith("json"):
                    part = part[4:].strip()
                if part.startswith("{"):
                    result = part
                    break
        disease_data = json.loads(result)
        return jsonify({"status": "ok", "data": disease_data})
    except Exception as e:
        print("Disease JSON parse error:", e, result[:200])
        return jsonify({"error": "parse_error"})

# ──────────────────────────────────────────
#   RUN
# ──────────────────────────────────────────
if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)