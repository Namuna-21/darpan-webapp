from textblob import TextBlob
from flask_jwt_extended import create_access_token , jwt_required, get_jwt_identity
from werkzeug.security import check_password_hash , generate_password_hash
from flask import Blueprint, request, jsonify
from datetime import datetime, timedelta, date
from zoneinfo import ZoneInfo
from .models import User , Thought
from . import db
import os 
import google.generativeai as genai


# ==================== CONSTANTS ====================
NEPAL_TZ = ZoneInfo("Asia/Kathmandu")  # Nepal timezone
VALID_CATEGORIES = ['worries', 'fears', 'goals', 'emotion']


# ==================== TIMEZONE HELPERS ====================
def now_nepal():
    """Get current Nepal time."""
    return datetime.now(NEPAL_TZ)

def start_of_day_nepal(days_ago=0):
    """Get start of day in Nepal time, adjusted for days ago, in UTC for DB query."""
    dt = now_nepal().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return dt.astimezone(ZoneInfo("UTC"))

def start_of_week_nepal(weeks_ago=0):
    """Get start of the week in Nepal time, in UTC for DB query."""
    today = now_nepal()
    start_week = today - timedelta(days=today.weekday() + weeks_ago * 7)
    start_week = start_week.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_week.astimezone(ZoneInfo("UTC"))

# ==================== GEMINI AI SETUP ====================
genai_key = os.getenv("GEMINI_API_KEY")
genai.configure(api_key=genai_key)
model = genai.GenerativeModel("models/gemini-2.5-flash")# free tier model

# ==================== STATS & PROMPT HELPERS ====================
# ---------------------- AI Feedback Helpers ----------------------
def calculate_stats(contents):
    """Calculate stats WITHOUT storing actual content - privacy-safe."""
    total_entries = len(contents)
    stress_count = 0
    growth_count = 0
    category_count = {}
    emotion_breakdown = {"positive": 0, "negative": 0, "neutral": 0}
    
    for c in contents:
        category_count[c.category] = category_count.get(c.category, 0) + 1

        if c.category in ["worries", "fears"]:
            stress_count += 1
        elif c.category == "emotion":
            if c.emotion_type == "negative":
                stress_count += 1
                emotion_breakdown["negative"] += 1
            elif c.emotion_type == "positive":
                growth_count += 1
                emotion_breakdown["positive"] += 1
            else:
                emotion_breakdown["neutral"] += 1
        elif c.category == "goals":
            growth_count += 1

    stress_percent = round((stress_count / total_entries) * 100, 2) if total_entries else 0
    growth_percent = round((growth_count / total_entries) * 100, 2) if total_entries else 0
    dominant_category = max(category_count, key=category_count.get) if category_count else None

    return {
        "total_entries": total_entries,
        "stress_count": stress_count,
        "growth_count": growth_count,
        "stress_activity_percent": stress_percent,
        "growth_activity_percent": growth_percent,
        "category_count": category_count,
        "emotion_breakdown": emotion_breakdown,
        "dominant_category": dominant_category
    }
 
def get_last_7_days_trend(user_id):
    """
    Returns last 7 days stress/growth trend for graph (frontend ready)
    """

    today = now_nepal().date()
    trend_data = []

    for i in range(6, -1, -1):  # last 7 days (old → new)
        day = today - timedelta(days=i)

        start = datetime(day.year, day.month, day.day, tzinfo=NEPAL_TZ).astimezone(ZoneInfo("UTC"))
        end = start + timedelta(days=1)

        contents = Thought.query.filter(
            Thought.user_id == user_id,
            Thought.date >= start,
            Thought.date < end
        ).all()

        stats = calculate_stats(contents)

        trend_data.append({
           "date": day.isoformat(),
           "date_label": day.strftime("%a"),
           "stress_activity_percent": stats["stress_activity_percent"],
           "growth_activity_percent": stats["growth_activity_percent"],
           "total_entries": stats["total_entries"]
        })

    return trend_data    

def build_daily_prompt_privacy_safe(stats, yesterday_stress_percent):
    category_summary = ", ".join([f"{k}: {v}" for k, v in stats["category_count"].items()])

    trend_direction = "increased" if stats["stress_activity_percent"] > yesterday_stress_percent else "decreased"
    stress_change = round(abs(stats["stress_activity_percent"] - yesterday_stress_percent), 2)

    return f"""
You are a warm, supportive mental wellness companion giving a DAILY reflection.

You are NOT analyzing personal thoughts. Only statistical patterns.

========================
DATA
========================
- Entries: {stats['total_entries']}
- Categories: {category_summary}
- Stress: {stats['stress_activity_percent']}%
- Growth: {stats['growth_activity_percent']}%
- Dominant: {stats['dominant_category']}
- Stress trend vs yesterday: {trend_direction} by {stress_change}%

========================
OUTPUT FORMAT (STRICT)
========================

REFLECTION:
2–3 sentences about today's emotional pattern. Keep it simple and light.

INSIGHT:
1–2 sentences about dominant category meaning.

SUGGESTION:
1 small, practical action for today.

CLOSING:
1 short encouraging sentence.

========================
RULES
========================
- 80–120 words total
- Very natural tone
- No robotic phrasing
- No incomplete sentences
""".strip()

def build_weekly_prompt_privacy_safe(stats, last_week_stress_percent):
    category_summary = ", ".join([f"{k}: {v}" for k, v in stats["category_count"].items()])

    trend_direction = "increased" if stats["stress_activity_percent"] > last_week_stress_percent else "decreased"
    stress_change = round(abs(stats["stress_activity_percent"] - last_week_stress_percent), 2)

    return f"""
You are a warm, emotionally intelligent mental wellness companion.

You are NOT analyzing personal thoughts. You are ONLY interpreting statistical patterns.

You must sound natural, human, and supportive. Avoid robotic, report-like, or overly formal language.

========================
DATA (DO NOT REPEAT RAW NUMBERS BLINDLY)
========================
- Total entries: {stats['total_entries']}
- Category distribution: {category_summary}
- Stress level: {stats['stress_activity_percent']}%
- Growth level: {stats['growth_percent']}%
- Dominant focus: {stats['dominant_category']}
- Stress trend vs last week: {trend_direction} by {stress_change}%

========================
STRICT OUTPUT FORMAT (FOLLOW EXACTLY)
========================

REFLECTION:
Write 3–5 complete sentences describing the overall emotional pattern of the week.
- Must feel natural and human
- Do NOT use phrases like "It sounds like"
- Do NOT sound like a report
- Must NOT end abruptly

INSIGHT:
Write 2–3 sentences explaining what the dominant category ({stats['dominant_category']}) may suggest about the user's mental focus or lifestyle pattern.

SUGGESTIONS:
Give 2 practical, realistic actions for next week.
- Each must be short and actionable
- Use bullet points

CLOSING:
Write 1 short encouraging sentence that feels warm and human.

========================
IMPORTANT RULES
========================
- MUST follow all 4 sections
- MUST be at least 120–180 words total
- NEVER end mid-sentence
- NEVER sound clinical or robotic
- DO NOT repeat raw numbers excessively
- DO NOT assume personal life events
- Keep tone supportive and human
""".strip()


def ensure_complete_response(text):
    if not text:
        return "You're showing up and reflecting—that itself matters. Keep going."

    text = text.strip()

    # Fix incomplete sentence ending
    if text and text[-1] not in ".!?":
        text += "."

    # Only fallback if EXTREMELY short (almost empty)
    if len(text.split()) < 5:
        return "You're making an effort to reflect, and that matters. Try taking one small step forward today."

    return text

# ==================== INITIALIZE CACHES & BLUEPRINT ====================
_daily_feedback_cache = {}
_weekly_feedback_cache = {}
api = Blueprint('api', __name__)

# ==================== AUTHENTICATION ROUTES ====================
@api.route('/api/signup', methods=['POST'])
def api_signup():
    data = request.get_json()
    email = data.get('email', '').strip().lower()
    first_name = data.get('first_name')
    password1 = data.get('password')
    password2 = data.get('confirm_password')

    if not email or not first_name or not password1 or not password2:
        return jsonify({"error": "All fields required"}), 400
    if password1 != password2:
        return jsonify({"error": "Passwords do not match"}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already exists"}), 400

    new_user = User(
        email=email,
        first_name=first_name,
        password=generate_password_hash(password1)
    )
    db.session.add(new_user)
    db.session.commit()

    token = create_access_token(identity=str(new_user.id))
    return jsonify({"message": "User of darpan created", "token": token}), 201

@api.route('/api/login', methods=['POST'])
def api_login():
    data = request.get_json()

    if not data:
        return jsonify({"error": "No JSON data received"}), 400

    email = data.get('email', '').strip().lower()
    password = data.get('password')

    if not email or not password:
        return jsonify({"error": "Email and password required"}), 400

    user = User.query.filter_by(email=email).first()

    if not user:
        return jsonify({"error": "User not found"}), 404

    if not check_password_hash(user.password, password):
        return jsonify({"error": "Wrong password"}), 401

    token = create_access_token(identity=str(user.id))


    return jsonify({
        "message": "Login is successful",
        "token": token
    }), 200
    
@api.route('/api/profile', methods=['GET'])
@jwt_required()
def api_profile():
    user_id = int(get_jwt_identity())
    user = db.session.get(User, user_id)

    if not user:
        return jsonify({"error": "User not found"}), 404

    return jsonify({
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name
    }), 200
    
# ==================== THOUGHTS CRUD ROUTES ====================
@api.route('/api/thoughts', methods=['POST'])
@jwt_required()
def create_content():
    data = request.get_json()
    content_text = data.get('content')
    category = (data.get('category') or "").lower()

    if not content_text:
        return jsonify({"error": "content is required"}), 400
    
    if len(content_text) > 1000:
        return jsonify({"error": "content must be under 1000 characters"}), 400
    
    if category not in VALID_CATEGORIES:
        return jsonify({"error": f"Invalid category. Must be one of {VALID_CATEGORIES}"}), 400

    user_id = int(get_jwt_identity())
    sentiment_score = None
    emotion_type = None
    
    if category == "emotion":
        blob = TextBlob(content_text)
        polarity = blob.sentiment.polarity #-1 to +1
        sentiment_score = polarity
        
        if polarity > 0.1:
            emotion_type = "positive"
        elif polarity < -0.1:
            emotion_type = "negative"
        else:
            emotion_type = "neutral"
    
    new_content = Thought(
        content = content_text,
        category = category,
        user_id = user_id,
        sentiment_score = sentiment_score,
        emotion_type = emotion_type
    )
    db.session.add(new_content)
    db.session.commit()

    return jsonify({"message": "Content created", "content_id": new_content.id}), 201

@api.route('/api/thoughts', methods=['GET'])
@jwt_required()
def get_content():
    user_id = int(get_jwt_identity())
    contents = Thought.query.filter_by(user_id=user_id).all()
    contents_list = [{"id": c.id, "content": c.content, "category": c.category, "emotion_type": c.emotion_type ,"sentiment_score": c.sentiment_score , "date": c.date.isoformat() if c.date else None} for c in contents]
    return jsonify({"thoughts": contents_list}), 200

@api.route('/api/thoughts/filter' , methods=['GET'])
@jwt_required()
def get_content_by_category():
    user_id = int(get_jwt_identity())
    category = request.args.get('category','').lower()
    if category not in VALID_CATEGORIES:
        return jsonify({"error": f"Invalid category. Choose one of {VALID_CATEGORIES}"}), 400
    
    contents = Thought.query.filter_by(user_id = user_id , category = category).all()
    return jsonify([{"id": c.id , "content": c.content , "date": c.date.isoformat() if c.date else None} for c in contents]), 200


@api.route('/api/thoughts/<int:content_id>', methods=['PUT'])
@jwt_required()
def update_content(content_id):
    data = request.get_json()
    new_content = data.get('content')
    new_category = data.get('category', '').lower()
    if not new_content:
        return jsonify({"error": " content is required"}), 400
    if len(new_content) > 1000:
        return jsonify({"error": "content must be under 1000 characters"}), 400
    if new_category not in VALID_CATEGORIES:
        return jsonify({"error": f"Invalid category. Must be one of {VALID_CATEGORIES}"}), 400

    user_id = int(get_jwt_identity())
    contents = db.session.get(Thought, content_id)

    if not contents or contents.user_id != user_id:
        return jsonify({"error": "content not found"}), 404

    contents.content = new_content
    contents.category = new_category
    
    if new_category == "emotion":
        blob = TextBlob(new_content)
        polarity = blob.sentiment.polarity
        contents.sentiment_score = polarity

        if polarity > 0.1:
            contents.emotion_type = "positive"
        elif polarity < -0.1:
            contents.emotion_type = "negative"
        else:
            contents.emotion_type = "neutral"
    else:
        # Clear sentiment fields if category changed away from emotion
        contents.sentiment_score = None
        contents.emotion_type = None
    db.session.commit()
    return jsonify({"message": "Content updated"}), 200


@api.route('/api/thoughts/<int:content_id>', methods=['DELETE'])
@jwt_required()
def delete_content(content_id):
    user_id = int(get_jwt_identity())
    contents = db.session.get(Thought, content_id)

    if not contents or contents.user_id != user_id:
        return jsonify({"error": "Content not found"}), 404

    db.session.delete(contents)
    db.session.commit()
    return jsonify({"message": "Contents deleted"}), 200

@api.route('/api/thoughts/week', methods=['GET'])
@jwt_required()
def get_week_content():
    user_id = int(get_jwt_identity()) 
     # Start of this week in UTC (Nepal time aware)
    week_ago_utc = start_of_week_nepal()     
    contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= week_ago_utc
    ).all()
    return jsonify([{"id": c.id , "content": c.content , "category": c.category , "date":c.date.isoformat() if c.date else None} for c in contents]) , 200


# ==================== ANALYTICS ROUTES ====================

@api.route('/api/summary/week', methods=['GET'])
@jwt_required()
def get_week_summary():
    user_id = int(get_jwt_identity())
    week_ago_utc = start_of_week_nepal()        # start of this week
    last_week_ago_utc = start_of_week_nepal(1)  # start of last week

    this_week_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= week_ago_utc
    ).all()

    last_week_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= last_week_ago_utc,
        Thought.date < week_ago_utc
    ).all()

    # If no entries this week
    if not this_week_contents:
        return jsonify({
            "total_entries": 0,
            "distribution": {"stress_activity_percent": 0, "growth_activity_percent": 0},
            "dominant_category": None,
            "trend": {"focus": None, "compared_to": "last_week", "percent_change": 0}
        }), 200

    # Calculate stats using shared helper
    this_week = calculate_stats(this_week_contents)
    last_week = calculate_stats(last_week_contents) if last_week_contents else None
    last_week_stress_percent = last_week["stress_activity_percent"] if last_week else 0
    last_week_growth_percent = last_week["growth_activity_percent"] if last_week else 0

    # Trend calculation
    if this_week["stress_activity_percent"] >= this_week["growth_activity_percent"]:
        focus = "stress"
        percent_change = round(this_week["stress_activity_percent"] - last_week_stress_percent, 2)
    else:
        focus = "growth"
        percent_change = round(this_week["growth_activity_percent"] - last_week_growth_percent, 2)

    return jsonify({
        "total_entries": this_week["total_entries"],
        "distribution": {
            "stress_activity_percent": this_week["stress_activity_percent"],
            "growth_activity_percent": this_week["growth_activity_percent"]
        },
        "dominant_category": this_week["dominant_category"],
        "trend": {
            "focus": focus,
            "compared_to": "last_week",
            "percent_change": percent_change
        }
    }), 200

# ==================== AI FEEDBACK ROUTES ====================
@api.route('/api/feedback/daily', methods=['GET'])
@jwt_required()
def get_daily_feedback():
    global _daily_feedback_cache 
    user_id = int(get_jwt_identity())
    cache_key = f"{user_id}:{date.today()}"

    # Return cached feedback if already generated today
    if cache_key in _daily_feedback_cache:
        return jsonify({
            "ai_feedback": _daily_feedback_cache[cache_key],
            "cached": True
        }), 200

    today_start_utc = start_of_day_nepal()
    yesterday_start_utc = start_of_day_nepal(1)

    today_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= today_start_utc
    ).all()

    if not today_contents:
        return jsonify({
            "message": "No entries found for today. Start logging your thoughts!"
        }), 200

    yesterday_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= yesterday_start_utc,
        Thought.date < today_start_utc
    ).all()

    # ================== STATS ==================
    today_stats = calculate_stats(today_contents)
    yesterday_stats = calculate_stats(yesterday_contents) if yesterday_contents else None

    # ================== FIX 1: USE CORRECT KEY ==================
    yesterday_stress_percent = (
        yesterday_stats["stress_activity_percent"] if yesterday_stats else 0
    )

    # ================== AI PROMPT ==================
    prompt = build_daily_prompt_privacy_safe(
        today_stats,
        yesterday_stress_percent
    )

    try:
        response = model.generate_content(
            prompt,
            generation_config={
                "max_output_tokens": 600,
                "temperature": 0.7,
                "top_p": 0.7
            }
        )

        print("RAW GEMINI:", response.text)
        ai_feedback = ensure_complete_response(response.text)

    except Exception as e:
        return jsonify({"error": f"Gemini API error: {str(e)}"}), 500

    # ================== CACHE ==================
    _daily_feedback_cache[cache_key] = ai_feedback

    # ================== FIX 2 + 3: RESPONSE KEYS ==================
    return jsonify({
        "period": "daily",
        "total_entries": today_stats["total_entries"],

        # ✅ FIXED FIELD NAMES
        "stress_activity_percent": today_stats["stress_activity_percent"],
        "growth_activity_percent": today_stats["growth_activity_percent"],

        "dominant_category": today_stats["dominant_category"],
        "category_count": today_stats["category_count"],
        "emotion_breakdown": today_stats["emotion_breakdown"],

        "yesterday_stress_percent": yesterday_stress_percent,
        "ai_feedback": ai_feedback,
        "cached": False
    }), 200

@api.route('/api/weekly', methods=['GET'])
@jwt_required()
def get_weekly():
    global _weekly_feedback_cache
    user_id = int(get_jwt_identity())
    cache_key = f"{user_id}:{date.today().isocalendar()[1]}"

    # Return cached result if already generated this week
    if cache_key in _weekly_feedback_cache:
        return jsonify(_weekly_feedback_cache[cache_key]), 200

    week_ago_utc = start_of_week_nepal()
    last_week_ago_utc = start_of_week_nepal(1)

    # ================== DB QUERIES ==================
    this_week_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= week_ago_utc
    ).all()

    if not this_week_contents:
        return jsonify({
            "message": "No entries found for this week. Start logging your thoughts!"
        }), 200

    last_week_contents = Thought.query.filter(
        Thought.user_id == user_id,
        Thought.date >= last_week_ago_utc,
        Thought.date < week_ago_utc
    ).all()

    # ================== STATS ==================
    this_week = calculate_stats(this_week_contents)
    last_week = calculate_stats(last_week_contents) if last_week_contents else None

    # ================== FIX 1: USE CORRECT KEYS ==================
    last_week_stress_percent = (
        last_week["stress_activity_percent"] if last_week else 0
    )
    last_week_growth_percent = (
        last_week["growth_activity_percent"] if last_week else 0
    )

    # ================== TREND CALCULATION ==================
    if this_week["stress_activity_percent"] >= this_week["growth_activity_percent"]:
        focus = "stress"
        percent_change = round(
            this_week["stress_activity_percent"] - last_week_stress_percent,
            2
        )
    else:
        focus = "growth"
        percent_change = round(
            this_week["growth_activity_percent"] - last_week_growth_percent,
            2
        )

    # ================== AI PROMPT ==================
    prompt = build_weekly_prompt_privacy_safe(
        this_week,
        last_week_stress_percent
    )

    try:
        response = model.generate_content(
            prompt,
            generation_config={
                "max_output_tokens": 600,
                "temperature": 0.7,
                "top_p": 0.7
            }
        )

        print("RAW GEMINI:", response.text)
        ai_feedback = ensure_complete_response(response.text)

    except Exception as e:
        return jsonify({"error": f"Gemini API error: {str(e)}"}), 500

    # ================== CATEGORY DISTRIBUTION ==================
    category_distribution = [
        {"category": k, "count": v}
        for k, v in this_week["category_count"].items()
    ]

    # ================== FINAL RESPONSE ==================
    result = {
        "trend_7_days": get_last_7_days_trend(user_id),
        "total_entries": this_week["total_entries"],

        # ✅ FIXED CONSISTENT KEYS
        "distribution": {
            "stress_activity_percent": this_week["stress_activity_percent"],
            "growth_activity_percent": this_week["growth_activity_percent"]
        },

        "dominant_category": this_week["dominant_category"],

        "trend": {
            "focus": focus,
            "percent_change": percent_change
        },

        "category_distribution": category_distribution,
        "emotion_breakdown": this_week["emotion_breakdown"],

        "ai_feedback": ai_feedback,
        "cached": False
    }

    # ================== CACHE ==================
    _weekly_feedback_cache[cache_key] = result

    return jsonify(result), 200

@api.route('/api/analytics/trend-7days', methods=['GET'])
@jwt_required()
def trend_7days():
    user_id = int(get_jwt_identity())
    return jsonify(get_last_7_days_trend(user_id)), 200