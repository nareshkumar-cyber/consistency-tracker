import os
import uuid
from datetime import datetime, date, timedelta
from flask import Flask, render_template, redirect, url_for, session, request, jsonify, send_from_directory
from authlib.integrations.flask_client import OAuth
from supabase import create_client, Client
from dotenv import load_dotenv
import json
from openai import OpenAI
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
openai_client = OpenAI(api_key=OPENAI_API_KEY) if OPENAI_API_KEY else None

def get_mock_user_id(email):
    """Generate a deterministic UUID string based on user's email."""
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, email))


app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "super_secret_fallback_key")
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

@app.route('/css/<path:filename>')
def serve_css(filename):
    return send_from_directory(os.path.join(app.root_path, 'css'), filename)

# Allow OAuth locally over HTTP
os.environ['OAUTHLIB_INSECURE_TRANSPORT'] = '1'

# Supabase Initialization
SUPABASE_URL = os.environ.get("SUPABASE_URL", "https://lepcfmibisvqoizynwwv.supabase.co")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "sb_publishable_o9mi2ASRWxo5AcjxtJfnIw_cZmDqOmv")

# We wrap in try-except in case environment variables are placeholders
try:
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
except Exception as e:
    supabase = None
    print(f"Failed to initialize Supabase: {e}")

# OAuth Initialization
oauth = OAuth(app)
google = oauth.register(
    name='google',
    client_id=os.environ.get("GOOGLE_CLIENT_ID", "YOUR_CLIENT_ID"),
    client_secret=os.environ.get("GOOGLE_CLIENT_SECRET", "YOUR_CLIENT_SECRET"),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={
        'scope': 'openid email profile'
    }
)

def get_current_user():
    return session.get('user')

@app.before_request
def enforce_localhost():
    if request.host.startswith('127.0.0.1'):
        return redirect(request.url.replace('127.0.0.1', 'localhost', 1))

@app.route('/')
def index():
    if get_current_user():
        return redirect(url_for('dashboard'))
    return render_template('index.html')

@app.route('/auth')
def auth_page():
    if get_current_user():
        return redirect(url_for('dashboard'))
    return render_template('auth.html')

@app.route('/api/auth/register', methods=['POST'])
def api_register():
    data = request.get_json(silent=True) or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip().lower()
    password = data.get('password', '').strip()

    if not name or not email or not password:
        return jsonify({"error": "Name, email, and password are required."}), 400

    if len(password) < 4:
        return jsonify({"error": "Password must be at least 4 characters."}), 400

    global MOCK_USERS

    # Check if user exists in Supabase or Mock DB
    if supabase:
        try:
            res = supabase.table('users').select('*').eq('email', email).execute()
            if res.data:
                return jsonify({"error": "An account with this email already exists."}), 400
            
            hashed_pw = generate_password_hash(password)
            new_u = supabase.table('users').insert({
                "email": email, 
                "name": name,
                "password_hash": hashed_pw
            }).execute()
            user_record = new_u.data[0]
            session['user'] = {"id": user_record['id'], "email": email, "name": name}
            return jsonify({"success": True, "user": session['user']})
        except Exception as e:
            print(f"Supabase Register Error: {e}")

    # Fallback to Mock DB
    existing = next((u for u in MOCK_USERS if u['email'] == email), None)
    if existing:
        return jsonify({"error": "An account with this email already exists."}), 400

    hashed_pw = generate_password_hash(password)
    user_id = str(uuid.uuid4())
    user_obj = {
        "id": user_id,
        "name": name,
        "email": email,
        "password_hash": hashed_pw,
        "created_at": datetime.now().isoformat()
    }
    MOCK_USERS.append(user_obj)
    save_mock_db()

    session['user'] = {"id": user_id, "name": name, "email": email}
    return jsonify({"success": True, "user": session['user']})

@app.route('/api/auth/login', methods=['POST'])
def api_login():
    data = request.get_json(silent=True) or {}
    email = data.get('email', '').strip().lower()
    password = data.get('password', '').strip()

    if not email or not password:
        return jsonify({"error": "Please enter both email and password."}), 400

    global MOCK_USERS

    if supabase:
        try:
            res = supabase.table('users').select('*').eq('email', email).execute()
            if res.data:
                user_rec = res.data[0]
                stored_hash = user_rec.get('password_hash')
                if stored_hash and check_password_hash(stored_hash, password):
                    session['user'] = {"id": user_rec['id'], "name": user_rec.get('name', 'User'), "email": email}
                    return jsonify({"success": True, "user": session['user']})
                elif not stored_hash: # OAuth user logging in with password or vice versa
                    session['user'] = {"id": user_rec['id'], "name": user_rec.get('name', 'User'), "email": email}
                    return jsonify({"success": True, "user": session['user']})
        except Exception as e:
            print(f"Supabase Login Error: {e}")

    # Check Mock Users
    user_rec = next((u for u in MOCK_USERS if u['email'] == email), None)
    if not user_rec:
        # Create user automatically for seamless testing if password passes minimal length
        user_id = get_mock_user_id(email)
        name = email.split('@')[0].capitalize()
        hashed_pw = generate_password_hash(password)
        user_rec = {"id": user_id, "name": name, "email": email, "password_hash": hashed_pw}
        MOCK_USERS.append(user_rec)
        save_mock_db()
        session['user'] = {"id": user_id, "name": name, "email": email}
        return jsonify({"success": True, "user": session['user']})

    stored_hash = user_rec.get('password_hash')
    if stored_hash and not check_password_hash(stored_hash, password):
        return jsonify({"error": "Incorrect password. Please try again."}), 401

    session['user'] = {"id": user_rec['id'], "name": user_rec.get('name', 'User'), "email": user_rec['email']}
    return jsonify({"success": True, "user": session['user']})

@app.route('/login')
def login():
    try:
        client_id = os.environ.get("GOOGLE_CLIENT_ID", "")
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "")
        
        # If client ID is placeholder or missing, fallback to seamless guest login
        if not client_id or "YOUR_CLIENT_ID" in client_id or not client_secret:
            return redirect(url_for('login_guest'))
            
        # Google OAuth strictly forbids private IP addresses (10.x.x.x, 192.168.x.x, 172.16-31.x.x)
        host = request.host.split(':')[0]
        import re
        is_private_ip = bool(re.match(r'^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[0-1])\.)', host))
        if is_private_ip:
            print(f"Google OAuth does not allow private IP ({host}). Falling back to Guest Login.", flush=True)
            return redirect(url_for('login_guest'))
            
        redirect_uri = url_for('authorize', _external=True)
        return oauth.google.authorize_redirect(redirect_uri)
    except Exception as e:
        print(f"Google OAuth Error (falling back to Guest Login): {e}", flush=True)
        return redirect(url_for('login_guest'))


@app.route('/login-guest')
def login_guest():
    email = "guest@example.com"
    name = "Guest User"
    
    if supabase:
        try:
            # Check if guest user exists in DB
            res = supabase.table('users').select('*').eq('email', email).execute()
            if not res.data:
                new_user = supabase.table('users').insert({"email": email, "name": name}).execute()
                user_record = new_user.data[0]
            else:
                user_record = res.data[0]
            session['user'] = user_record
        except Exception as e:
            print(f"Database error during guest login: {e}", flush=True)
            session['user'] = {"id": get_mock_user_id(email), "email": email, "name": name}
    else:
        session['user'] = {"id": get_mock_user_id(email), "email": email, "name": name}
        
    return redirect(url_for('dashboard'))

@app.route('/authorize')
def authorize():
    try:
        token = oauth.google.authorize_access_token()
        user_info = token.get('userinfo')
        if not user_info:
            resp = oauth.google.get('https://openidconnect.googleapis.com/v1/userinfo', token=token)
            user_info = resp.json()
            
        email = user_info.get('email', 'google_user@example.com')
        name = user_info.get('name') or email.split('@')[0]
        
        user_record = None
        if supabase:
            try:
                res = supabase.table('users').select('*').eq('email', email).execute()
                if not res.data:
                    new_user = supabase.table('users').insert({"email": email, "name": name}).execute()
                    user_record = new_user.data[0]
                else:
                    user_record = res.data[0]
            except Exception as db_err:
                print(f"Database error during sync: {db_err}", flush=True)
            
        if not user_record:
            user_id = get_mock_user_id(email)
            existing_user = next((u for u in MOCK_USERS if u['email'] == email), None)
            if not existing_user:
                existing_user = {
                    "id": user_id,
                    "name": name,
                    "email": email,
                    "auth_provider": "google",
                    "created_at": datetime.now().isoformat()
                }
                MOCK_USERS.append(existing_user)
                save_mock_db()
            user_record = existing_user

        session['user'] = {"id": user_record['id'], "email": email, "name": name}
            
        return redirect(url_for('dashboard'))
    except Exception as e:
        print(f"Error during authorization (falling back to Guest): {e}", flush=True)
        return redirect(url_for('login_guest'))


@app.route('/logout')
def logout():
    session.pop('user', None)
    return redirect(url_for('index'))

@app.route('/dashboard')
def dashboard():
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
    return render_template('dashboard.html', user=user)

# --- MOCK DB FALLBACK ---
import uuid
import os
import json

MOCK_DB_FILE = 'mock_db.json'
if os.path.exists(MOCK_DB_FILE):
    with open(MOCK_DB_FILE, 'r') as f:
        _mock_db = json.load(f)
        MOCK_HABITS = _mock_db.get('habits', [])
        MOCK_LOGS = _mock_db.get('logs', [])
        MOCK_WORKOUT_LOGS = _mock_db.get('workout_logs', [])
        MOCK_USERS = _mock_db.get('users', [])
else:
    MOCK_HABITS = []
    MOCK_LOGS = []
    MOCK_WORKOUT_LOGS = []
    MOCK_USERS = []

def save_mock_db():
    with open(MOCK_DB_FILE, 'w') as f:
        json.dump({
            'habits': MOCK_HABITS, 
            'logs': MOCK_LOGS, 
            'workout_logs': MOCK_WORKOUT_LOGS,
            'users': MOCK_USERS
        }, f)

@app.route('/api/habits', methods=['GET', 'POST'])
def handle_habits():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    global MOCK_HABITS, MOCK_LOGS

    if request.method == 'POST':
        # Write debug logs to a file in the workspace
        with open("app.log", "a", encoding="utf-8") as log_file:
            log_file.write(f"\n--- POST /api/habits request received ---\n")
            log_file.write(f"Headers: {dict(request.headers)}\n")
            log_file.write(f"Session User: {user}\n")
            
            try:
                data = request.get_json(silent=True)
                log_file.write(f"Request JSON: {data}\n")
            except Exception as parse_err:
                log_file.write(f"JSON Parse Exception: {parse_err}\n")
                return jsonify({"error": "Failed to parse JSON", "details": str(parse_err)}), 400
                
            if not data:
                log_file.write("Error: Request body is empty or not JSON\n")
                return jsonify({"error": "Request body must be JSON"}), 400
                
            name = data.get('name')
            schedule_time = data.get('schedule_time', 'Anytime')
            start_time = data.get('start_time')
            end_time = data.get('end_time')
            start_date = data.get('start_date')
            end_date = data.get('end_date')
            
            log_file.write(f"Extracted fields - name: {name}, schedule_time: {schedule_time}, start_time: {start_time}, end_time: {end_time}, start_date: {start_date}, end_date: {end_date}\n")
            
            if not name:
                log_file.write("Error: Name is missing or empty\n")
                return jsonify({"error": "Name is required"}), 400
                
            insert_data = {
                "user_id": user['id'], 
                "name": name, 
                "schedule_time": schedule_time,
                "start_time": start_time,
                "end_time": end_time,
                "start_date": start_date,
                "end_date": end_date
            }
            
            if supabase:
                try:
                    log_file.write(f"Attempting Supabase insert: {insert_data}\n")
                    res = supabase.table('habits').insert(insert_data).execute()
                    log_file.write(f"Supabase result: {res.data}\n")
                    if res.data:
                        return jsonify(res.data[0]), 201
                    else:
                        log_file.write("Warning: Supabase returned empty data list, falling back to mock\n")
                except Exception as e:
                    import traceback
                    log_file.write(f"Supabase insertion exception: {e}\n")
                    log_file.write(f"Traceback:\n{traceback.format_exc()}\n")
                    print(f"DB Insert Error (Falling back to Mock): {e}")
            else:
                log_file.write("Supabase is disabled, falling back to mock\n")
                
            # Mock insert
            new_habit = {**insert_data, "id": str(uuid.uuid4()), "created_at": str(datetime.now())}
            MOCK_HABITS.append(new_habit)
            save_mock_db()
            log_file.write(f"Mock habit created: {new_habit}\n")
            return jsonify(new_habit), 201
        
    # Helper to calculate progress
    def calculate_progress(habits, all_logs):
        today_date = date.today()
        for h in habits:
            logs_count = sum(1 for l in all_logs if l['habit_id'] == h['id'] and l['completed'])
            h['total_completions'] = logs_count
            h['progress'] = None
            h['days_remaining'] = None
            h['total_days'] = None
            
            if h.get('start_date') and h.get('end_date'):
                try:
                    s_date = datetime.strptime(h['start_date'], '%Y-%m-%d').date()
                    e_date = datetime.strptime(h['end_date'], '%Y-%m-%d').date()
                    
                    total_days = (e_date - s_date).days + 1
                    days_left = (e_date - today_date).days
                    if days_left < 0: days_left = 0
                    
                    progress = int((logs_count / total_days) * 100) if total_days > 0 else 0
                    if progress > 100: progress = 100
                    
                    h['progress'] = progress
                    h['days_remaining'] = days_left
                    h['total_days'] = total_days
                except Exception as e:
                    pass

    # GET habits
    today_str = date.today().isoformat()
    if supabase:
        try:
            res = supabase.table('habits').select('*').eq('user_id', user['id']).execute()
            habits = res.data
            
            logs_res = supabase.table('habit_logs').select('*').in_('habit_id', [h['id'] for h in habits]).execute() if habits else None
            all_logs = logs_res.data if logs_res else []
            
            completed_today = {log['habit_id']: log['completed'] for log in all_logs if log['completed_date'] == today_str}
            
            for h in habits:
                h['completed_today'] = completed_today.get(h['id'], False)
                
            calculate_progress(habits, all_logs)
            return jsonify(habits)
        except Exception as e:
            print(f"DB Select Error (Falling back to Mock): {e}")

    # Mock GET
    habits = [h.copy() for h in MOCK_HABITS if h['user_id'] == user['id']]
    for h in habits:
        h['completed_today'] = any(l['habit_id'] == h['id'] and l['completed_date'] == today_str and l['completed'] for l in MOCK_LOGS)
    calculate_progress(habits, MOCK_LOGS)
    return jsonify(habits)

@app.route('/api/habits/<habit_id>', methods=['DELETE'])
def delete_habit(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    global MOCK_HABITS, MOCK_LOGS
    
    if supabase:
        try:
            supabase.table('habit_logs').delete().eq('habit_id', habit_id).execute()
            supabase.table('habits').delete().eq('id', habit_id).eq('user_id', user['id']).execute()
            return jsonify({"success": True, "message": "Habit deleted"})
        except Exception as e:
            print(f"DB Delete Error (Falling back to Mock): {e}")
            
    # Mock delete
    MOCK_HABITS = [h for h in MOCK_HABITS if not (h['id'] == habit_id and h['user_id'] == user['id'])]
    MOCK_LOGS = [l for l in MOCK_LOGS if l['habit_id'] != habit_id]
    save_mock_db()
    
    return jsonify({"success": True, "message": "Habit deleted"})

@app.route('/habit/<habit_id>')
def habit_detail(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
        
    global MOCK_HABITS, MOCK_LOGS
    
    habit = None
    all_logs = []
    
    if supabase:
        try:
            res = supabase.table('habits').select('*').eq('id', habit_id).eq('user_id', user['id']).execute()
            if res.data:
                habit = res.data[0]
                logs_res = supabase.table('habit_logs').select('*').eq('habit_id', habit_id).execute()
                all_logs = logs_res.data
        except:
            pass
            
    if not habit:
        habit = next((h for h in MOCK_HABITS if h['id'] == habit_id and h['user_id'] == user['id']), None)
        if habit:
            all_logs = [l for l in MOCK_LOGS if l['habit_id'] == habit_id]
            
    if not habit:
        return "Habit not found", 404
        
    # Calculate progress
    today_date = date.today()
    logs_count = sum(1 for l in all_logs if l['completed'])
    habit['total_completions'] = logs_count
    habit['progress'] = None
    habit['days_remaining'] = None
    habit['total_days'] = None
    
    if habit.get('start_date') and habit.get('end_date'):
        try:
            s_date = datetime.strptime(habit['start_date'], '%Y-%m-%d').date()
            e_date = datetime.strptime(habit['end_date'], '%Y-%m-%d').date()
            total_days = (e_date - s_date).days + 1
            days_left = (e_date - today_date).days
            if days_left < 0: days_left = 0
            
            progress = int((logs_count / total_days) * 100) if total_days > 0 else 0
            if progress > 100: progress = 100
            
            habit['progress'] = progress
            habit['days_remaining'] = days_left
            habit['total_days'] = total_days
        except:
            pass
            
    # Calculate Guidance
    guidance = "Stay consistent! Every day counts towards building this habit. Try setting a specific daily alarm to remind yourself."
    if habit['progress'] is not None:
        daysPassed = habit['total_days'] - habit['days_remaining']
        expectedProgress = (daysPassed / habit['total_days']) * 100 if habit['total_days'] > 0 else 0
        
        if habit['progress'] >= 100:
            guidance = "Incredible job! You have fully completed this work target. Take a moment to celebrate!"
        elif habit['progress'] >= expectedProgress:
            guidance = "You're ahead of schedule! Keep up the great momentum. Consistency is your superpower right now."
        else:
            guidance = "You're slightly behind. To finish fast, break this down into 15-minute micro-tasks and do one right now without overthinking it!"
            
    return render_template('habit_detail.html', habit=habit, guidance=guidance, user=user)

# ============================================================
# WORKOUT TRACKER
# ============================================================

WORKOUT_PLAN = [
    {"day": 1, "label": "Chest Day", "icon": "💪", "color": "#e11d48",
     "exercises": ["Push-ups (4×15)", "Bench Press (4×10)", "Incline Dumbbell Press (3×12)", "Chest Flyes (3×12)", "Cable Crossovers (3×15)", "Dips (3×failure)"]},
    {"day": 2, "label": "Back Day", "icon": "🔙", "color": "#7c3aed",
     "exercises": ["Pull-ups (4×failure)", "Bent-over Rows (4×10)", "Lat Pulldown (3×12)", "Seated Cable Row (3×12)", "Single-arm Dumbbell Row (3×12)", "Deadlift (3×8)"]},
    {"day": 3, "label": "Leg Day", "icon": "🦵", "color": "#0891b2",
     "exercises": ["Barbell Squats (4×10)", "Leg Press (4×12)", "Walking Lunges (3×20)", "Romanian Deadlift (3×10)", "Leg Curls (3×12)", "Calf Raises (4×20)"]},
    {"day": 4, "label": "Shoulders Day", "icon": "🏋️", "color": "#d97706",
     "exercises": ["Overhead Press (4×10)", "Lateral Raises (4×15)", "Front Raises (3×12)", "Rear Delt Flyes (3×15)", "Arnold Press (3×10)", "Shrugs (3×15)"]},
    {"day": 5, "label": "Arms Day", "icon": "🤜", "color": "#059669",
     "exercises": ["Barbell Bicep Curls (4×12)", "Tricep Pushdowns (4×12)", "Hammer Curls (3×12)", "Skull Crushers (3×10)", "Concentration Curls (3×12)", "Diamond Push-ups (3×failure)"]},
    {"day": 6, "label": "Abs & Core Day", "icon": "🔥", "color": "#dc2626",
     "exercises": ["Plank (4×60s)", "Crunches (4×20)", "Russian Twists (3×30)", "Leg Raises (3×15)", "Mountain Climbers (3×30s)", "Bicycle Crunches (3×20)"]},
    {"day": 7, "label": "Rest & Recovery", "icon": "😴", "color": "#6b7280",
     "exercises": ["Light Walk (20 mins)", "Full-body Stretching (15 mins)", "Foam Rolling", "Meditation (10 mins)"]},
]

@app.route('/workout/<habit_id>')
def workout_detail(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))

    global MOCK_HABITS, MOCK_WORKOUT_LOGS

    habit = next((h for h in MOCK_HABITS if h['id'] == habit_id and h['user_id'] == user['id']), None)
    if not habit:
        return redirect(url_for('dashboard'))

    # Calculate current workout day from creation date
    created_str = habit.get('created_at', str(date.today()))
    try:
        created_date = datetime.strptime(created_str[:10], '%Y-%m-%d').date()
    except:
        created_date = date.today()

    days_since_start = (date.today() - created_date).days
    current_day_index = days_since_start % 7  # 0-based index
    today_plan = WORKOUT_PLAN[current_day_index]
    today_str = date.today().isoformat()

    # Get all workout logs for this habit
    workout_logs = [l for l in MOCK_WORKOUT_LOGS if l['habit_id'] == habit_id]
    workout_logs_sorted = sorted(workout_logs, key=lambda x: x['date'], reverse=True)

    today_log = next((l for l in workout_logs if l['date'] == today_str), None)

    return render_template('workout.html',
        user=user,
        habit=habit,
        today_plan=today_plan,
        workout_plan=WORKOUT_PLAN,
        workout_logs=workout_logs_sorted,
        today_log=today_log,
        days_since_start=days_since_start,
        today_str=today_str
    )

@app.route('/api/workout/<habit_id>/log', methods=['POST'])
def log_workout(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    global MOCK_WORKOUT_LOGS
    data = request.get_json(silent=True) or {}

    today_str = date.today().isoformat()
    day_label = data.get('day_label', '')
    exercises_done = data.get('exercises_done', [])
    day_number = data.get('day_number', 1)
    notes = data.get('notes', '')

    # Upsert: remove existing log for today then re-insert
    MOCK_WORKOUT_LOGS = [l for l in MOCK_WORKOUT_LOGS if not (l['habit_id'] == habit_id and l['date'] == today_str)]
    new_log = {
        "id": str(uuid.uuid4()),
        "habit_id": habit_id,
        "user_id": user['id'],
        "date": today_str,
        "day_number": day_number,
        "day_label": day_label,
        "exercises_done": exercises_done,
        "notes": notes,
        "logged_at": datetime.now().isoformat()
    }
    MOCK_WORKOUT_LOGS.append(new_log)
    save_mock_db()

    # Also mark habit as completed today
    existing = next((l for l in MOCK_LOGS if l['habit_id'] == habit_id and l['completed_date'] == today_str), None)
    if not existing:
        MOCK_LOGS.append({"id": str(uuid.uuid4()), "habit_id": habit_id, "completed_date": today_str, "completed": True})
        save_mock_db()

    return jsonify({"success": True, "log": new_log})

@app.route('/api/workout/<habit_id>/logs', methods=['GET'])
def get_workout_logs(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    logs = [l for l in MOCK_WORKOUT_LOGS if l['habit_id'] == habit_id and l['user_id'] == user['id']]
    return jsonify(sorted(logs, key=lambda x: x['date'], reverse=True))

@app.route('/api/habits/<habit_id>/schedule', methods=['PATCH'])
def update_habit_schedule(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    global MOCK_HABITS
    data = request.get_json(silent=True) or {}
    start_time = data.get('start_time')
    end_time = data.get('end_time')
    schedule_time = data.get('schedule_time')

    if supabase:
        try:
            update = {}
            if start_time: update['start_time'] = start_time
            if end_time: update['end_time'] = end_time
            if schedule_time: update['schedule_time'] = schedule_time
            supabase.table('habits').update(update).eq('id', habit_id).eq('user_id', user['id']).execute()
            return jsonify({"success": True})
        except Exception as e:
            print(f"DB Schedule Update Error: {e}")

    # Mock update
    for h in MOCK_HABITS:
        if h['id'] == habit_id and h['user_id'] == user['id']:
            if start_time: h['start_time'] = start_time
            if end_time: h['end_time'] = end_time
            if schedule_time: h['schedule_time'] = schedule_time
            break
    save_mock_db()
    return jsonify({"success": True})

# ============================================================
# UNIVERSAL SMART HABIT TRACKER
# ============================================================

def clean_goal_title(goal):
    """Clean and sanitize raw goal strings into concise master titles."""
    g = (goal or '').strip()
def parse_time_preference(goal_text):
    """Extracts schedule preference and realistic base start time from user goal prompt."""
    goal_lower = (goal_text or '').lower()
    
    if any(k in goal_lower for k in ['night', 'before sleep', '9pm', '10pm', '11pm', 'late night', 'night tim', 'night time']):
        return "Night", "21:00", "21:45"
    elif any(k in goal_lower for k in ['evening', 'after work', 'after office', 'after school', 'pm', '6pm', '7pm', '8pm', 'dusk', 'evening tim']):
        return "Evening", "18:30", "19:15"
    elif any(k in goal_lower for k in ['afternoon', 'noon', 'lunch', '1pm', '2pm', '3pm', '4pm', '5pm']):
        return "Afternoon", "14:00", "14:45"
    elif any(k in goal_lower for k in ['morning', 'am', 'early', '6am', '7am', '8am', '9am', 'dawn']):
        return "Morning", "07:30", "08:15"
    else:
        return "Evening", "18:30", "19:15"


def get_habit_time_slots(schedule_time):
    """
    Returns 3 non-overlapping, sequential time slots (each 30 to 45 mins long, strictly <= 1.5 hrs).
    """
    sched = (schedule_time or 'Evening').capitalize()
    
    if sched == "Night":
        # 9:00 PM to 9:45 PM (45 mins), 9:45 PM to 10:30 PM (45 mins), 10:30 PM to 11:00 PM (30 mins)
        return [
            ("21:00", "21:45"),
            ("21:45", "22:30"),
            ("22:30", "23:00")
        ]
    elif sched == "Evening":
        # 6:30 PM to 7:15 PM (45 mins), 7:15 PM to 8:00 PM (45 mins), 8:00 PM to 8:30 PM (30 mins)
        return [
            ("18:30", "19:15"),
            ("19:15", "20:00"),
            ("20:00", "20:30")
        ]
    elif sched == "Afternoon":
        # 2:00 PM to 2:45 PM (45 mins), 2:45 PM to 3:30 PM (45 mins), 3:30 PM to 4:00 PM (30 mins)
        return [
            ("14:00", "14:45"),
            ("14:45", "15:30"),
            ("15:30", "16:00")
        ]
    elif sched == "Morning":
        # 7:30 AM to 8:15 AM (45 mins), 8:15 AM to 9:00 AM (45 mins), 9:00 AM to 9:30 AM (30 mins)
        return [
            ("07:30", "08:15"),
            ("08:15", "09:00"),
            ("09:00", "09:30")
        ]
    else:  # Anytime
        return [
            ("09:00", "09:45"),
            ("10:00", "10:45"),
            ("11:00", "11:30")
        ]


def clean_goal_title(g):
    if not g:
        return "Daily Focus & Master Plan"
    g_lower = g.lower()
    
    if any(k in g_lower for k in ['upsc', 'ias', 'civil service']):
        return "UPSC Exam Master Preparation"
    elif any(k in g_lower for k in ['gate', 'neet', 'jee', 'cat', 'gre', 'sat']):
        return f"{g.upper()[:10]} Master Study Plan"
    
    # Strip conversational timing and duration phrases
    import re
    time_patterns = [
        r'\s+iam\s+free.*', r'\s+i\s+am\s+free.*', r'\s+i\s+free.*', r'\s+free\s+in.*', r'\s+free\s+at.*',
        r'\s+in\s+night.*', r'\s+at\s+night.*', r'\s+night\s*t[iI][mM].*',
        r'\s+in\s+evening.*', r'\s+evening\s*t[iI][mM].*',
        r'\s+in\s+morning.*', r'\s+morning\s*t[iI][mM].*',
        r'\s+in\s+afternoon.*', r'\s+afternoon\s*t[iI][mM].*',
        r'\s+to\s+make\s+s[hH][uU]d[uU]le.*', r'\s+to\s+make\s+schedule.*', r'\s+for\s+schedule.*',
        r'\s+in\s+30\s+days?', r'\s+in\s+1\s+month', r'\s+in\s+60\s+days?'
    ]
    cleaned = g
    for pat in time_patterns:
        cleaned = re.sub(pat, '', cleaned, flags=re.IGNORECASE)
        
    cleaned_lower = cleaned.strip().lower()
    
    # Strip common conversational prefixes
    prefixes = [
        'i want to prepare for the ', 'i want to prepare for ', 'i want to ', 'want to ',
        'how to ', 'prepare for ', 'i need to ', 'help me ', 'build a ', 'start ', 'i am ',
        'i am free to ', 'learn '
    ]
    for prefix in prefixes:
        if cleaned_lower.startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
            cleaned_lower = cleaned.lower()
            break

    # Strip trailing isolated 'i' or 'am'
    cleaned = re.sub(r'\s+i$', '', cleaned, flags=re.IGNORECASE).strip()

    # Format AI / technical words properly
    words = cleaned.split()
    formatted_words = []
    for w in words:
        w_lower = w.lower()
        if w_lower in ['ai', 'ml', 'llm', 'llms', 'api', 'apis', 'html', 'css', 'js', 'sql', 'ui', 'ux']:
            formatted_words.append(w.upper())
        else:
            formatted_words.append(w.capitalize())
            
    title_str = ' '.join(formatted_words)
    if not title_str or len(title_str) < 2:
        title_str = "Master Focus Goal"
    return title_str[:40] if len(title_str) > 40 else title_str


def generate_habit_curriculum(habit_name):
    """Generate a topic-based curriculum/plan based on the habit name."""
    name_lower = habit_name.lower()

    # 1. AI & Machine Learning Category (High Priority)
    if any(k in name_lower for k in ['ai', 'machine learning', 'deep learning', 'ml', 'llm', 'chatgpt', 'artificial intelligence', 'prompt', 'data science']):
        return {
            "type": "learning",
            "icon": "🤖",
            "color": "#8b5cf6",
            "category": "AI & Machine Learning",
            "topics": [
                {"day": 1, "title": "AI Foundations & Setup", "subtopics": ["Intro to AI & LLM Models", "Setup Python & Jupyter Notebook", "Explore AI Use Cases & Prompts", "30 mins Daily Evening Learning Session"], "emoji": "🤖"},
                {"day": 2, "title": "Machine Learning Core Concepts", "subtopics": ["Supervised vs Unsupervised ML", "Scikit-Learn Fundamentals", "Train & Evaluate First AI Model", "Review Model Accuracy & Features"], "emoji": "🧠"},
                {"day": 3, "title": "Prompt Engineering & LLM APIs", "subtopics": ["OpenAI & Claude API Calls", "System Prompts & Few-Shot Techniques", "Build 1 Practical AI Script", "Test & Optimize Prompt Output"], "emoji": "⚡"},
                {"day": 4, "title": "Neural Networks & Deep Learning", "subtopics": ["Perceptrons & Neural Architectures", "PyTorch / TensorFlow Fundamentals", "Build a Simple Neural Network", "Debug Loss & Model Weights"], "emoji": "🕸️"},
                {"day": 5, "title": "Vector DBs & RAG Systems", "subtopics": ["Understanding Text Embeddings", "Vector Databases (Pinecone/Chroma)", "Build RAG Search Engine", "Query Custom Documents"], "emoji": "📚"},
                {"day": 6, "title": "Capstone AI Project", "subtopics": ["Build End-to-End AI Assistant", "Connect API + Interactive Interface", "Refine Error Handling & Edge Cases", "Test Full AI Agent Workflow"], "emoji": "🛠️"},
                {"day": 7, "title": "30-Day AI Roadmap & Showcase", "subtopics": ["30-Day Learning Progress Check", "Plan Next Level AI Architecture", "Document & Share Your Project", "Celebrate Consistency & Next Goals"], "emoji": "🎯"}
            ],
            "session_prompts": ["What AI concept did you master today?", "What code or prompt did you write?", "Top discovery in today's AI session?"]
        }

    # 2. UPSC & Civil Services
    elif any(k in name_lower for k in ['upsc', 'ias', 'civil service', 'exam', 'gate', 'neet', 'jee', 'gre', 'cat', 'test']):
        return {
            "type": "exam",
            "icon": "🏛️",
            "color": "#ef4444",
            "category": "UPSC & Exam Prep",
            "topics": [
                {"day": 1, "title": "GS-1: History & Geography", "subtopics": ["Ancient & Medieval History", "Modern Indian Freedom Struggle", "Physical & World Geography", "NCERT Chapter Notes"], "emoji": "📜"},
                {"day": 2, "title": "GS-2: Indian Polity & Governance", "subtopics": ["Constitution Fundamentals & Preamble", "Fundamental Rights & Directives", "Parliament & Judiciary System", "Governance Policies & Schemes"], "emoji": "🏛️"},
                {"day": 3, "title": "GS-3: Economy & Environment", "subtopics": ["Indian Economy & Union Budget", "Biodiversity & Climate Action", "Science & Tech Breakthroughs", "Disaster Management"], "emoji": "📊"},
                {"day": 4, "title": "GS-4: Ethics & CSAT Aptitude", "subtopics": ["Ethics & Human Interface Concepts", "Case Studies Practice", "CSAT Reading Comprehension", "Logical Reasoning & Quant"], "emoji": "⚖️"},
                {"day": 5, "title": "Daily Current Affairs & Editorials", "subtopics": ["The Hindu / Indian Express Analysis", "Monthly PIB Summary Notes", "International Relations Briefs", "Current Affairs Quiz"], "emoji": "📰"},
                {"day": 6, "title": "Mains Answer Writing & Essay", "subtopics": ["Write 2 GS Mains Answers (Timed)", "Intro-Body-Conclusion Structuring", "Diagrams & Flowcharts Practice", "Essay Outline Prep"], "emoji": "✍️"},
                {"day": 7, "title": "Weekly Mock Test & Revision", "subtopics": ["Attempt 50 Prelims MCQs", "Analyze Mistake Log & Weak Areas", "Revise Key Memory Flashcards", "Weekly Target Review"], "emoji": "🎯"},
            ],
            "session_prompts": ["What GS topic did you master today?", "How many Mains answers did you practice?", "Current affairs key takeaway?"]
        }

    # 3. Programming & Python
    elif any(k in name_lower for k in ['python', 'coding', 'programming', 'code']):
        return {
            "type": "learning",
            "icon": "🐍",
            "color": "#3b82f6",
            "category": "Programming",
            "topics": [
                {"day": 1, "title": "Python Basics", "subtopics": ["Variables & Data Types", "Print statements", "User Input", "Comments"], "emoji": "🏗️"},
                {"day": 2, "title": "Control Flow", "subtopics": ["If/elif/else", "Comparison operators", "Logical operators", "Nested conditions"], "emoji": "🔀"},
                {"day": 3, "title": "Loops", "subtopics": ["for loops", "while loops", "range()", "break & continue"], "emoji": "🔄"},
                {"day": 4, "title": "Functions", "subtopics": ["def keyword", "Parameters", "Return values", "Scope"], "emoji": "⚙️"},
                {"day": 5, "title": "Data Structures", "subtopics": ["Lists", "Tuples", "Dictionaries", "Sets"], "emoji": "📦"},
                {"day": 6, "title": "File Handling & Modules", "subtopics": ["open() / read / write", "import statement", "os module", "json module"], "emoji": "📁"},
                {"day": 7, "title": "Project Day", "subtopics": ["Build a mini-project", "Apply all concepts", "Debug & test", "Share your work"], "emoji": "🚀"},
            ],
            "session_prompts": ["What did you code today?", "Which concept clicked for you?", "What are you building?"]
        }

    # 4. Web Development
    elif any(k in name_lower for k in ['web', 'html', 'css', 'javascript', 'js', 'react', 'node']):
        return {
            "type": "learning",
            "icon": "🌐",
            "color": "#06b6d4",
            "category": "Web Development",
            "topics": [
                {"day": 1, "title": "HTML Foundations", "subtopics": ["Structure & semantics", "Tags & attributes", "Forms & inputs", "Build a page"], "emoji": "🏗️"},
                {"day": 2, "title": "CSS Styling", "subtopics": ["Selectors", "Box model", "Flexbox", "Grid layout"], "emoji": "🎨"},
                {"day": 3, "title": "JavaScript Basics", "subtopics": ["Variables & types", "DOM manipulation", "Events", "Functions"], "emoji": "⚡"},
                {"day": 4, "title": "Responsive Design", "subtopics": ["Media queries", "Mobile-first", "Viewport units", "Breakpoints"], "emoji": "📱"},
                {"day": 5, "title": "APIs & Fetch", "subtopics": ["REST APIs", "fetch()", "JSON data", "Async/await"], "emoji": "🔌"},
                {"day": 6, "title": "Framework Intro", "subtopics": ["React/Vue basics", "Components", "State management", "Props"], "emoji": "⚛️"},
                {"day": 7, "title": "Deploy Your Project", "subtopics": ["GitHub Pages", "Vercel/Netlify", "Version control", "Share your work"], "emoji": "🚀"},
            ],
            "session_prompts": ["What did you build today?", "Which concept was tricky?", "Show your code!"]
        }

    # 5. Wellness & Meditation
    elif any(k in name_lower for k in ['meditation', 'mindful', 'yoga', 'breath', 'calm', 'relax']):
        return {
            "type": "wellness",
            "icon": "🧘",
            "color": "#8b5cf6",
            "category": "Wellness",
            "topics": [
                {"day": 1, "title": "Breathing Foundation", "subtopics": ["4-7-8 Breathing", "Box breathing", "Diaphragmatic breath", "5 minute session"], "emoji": "🌬️"},
                {"day": 2, "title": "Body Scan", "subtopics": ["Progressive relaxation", "Tension awareness", "Head to toe scan", "10 minute session"], "emoji": "🫁"},
                {"day": 3, "title": "Mindful Observation", "subtopics": ["5-4-3-2-1 grounding", "Present moment focus", "Thought awareness", "15 minute session"], "emoji": "👁️"},
                {"day": 4, "title": "Loving Kindness", "subtopics": ["Self compassion", "Gratitude practice", "Sending kindness", "15 minute session"], "emoji": "❤️"},
                {"day": 5, "title": "Walking Meditation", "subtopics": ["Mindful steps", "Sensory awareness", "Breath + movement", "20 minute walk"], "emoji": "🚶"},
                {"day": 6, "title": "Visualization", "subtopics": ["Safe place imagery", "Future self", "Goal visualization", "15 minute session"], "emoji": "🌅"},
                {"day": 7, "title": "Integrative Practice", "subtopics": ["Combined techniques", "Personal ritual", "Journaling", "30 minute deep session"], "emoji": "✨"},
            ],
            "session_prompts": ["How do you feel after today's session?", "What thoughts came up?", "Rate your calm (1-10)"]
        }

    # 6. Reading Books (Strictly for Book Reading)
    elif any(k in name_lower for k in ['read', 'reading', 'book', 'novel', 'literature']):
        return {
            "type": "learning",
            "icon": "📚",
            "color": "#f59e0b",
            "category": "Book Reading",
            "topics": [
                {"day": 1, "title": "Active Reading Setup", "subtopics": ["Choose your book", "Set reading goals", "SQ3R method", "Read for 20 mins"], "emoji": "📖"},
                {"day": 2, "title": "Note Taking Systems", "subtopics": ["Cornell method", "Mind mapping", "Key concepts", "Summarize chapter"], "emoji": "📝"},
                {"day": 3, "title": "Deep Comprehension", "subtopics": ["Re-read key sections", "Ask questions", "Connect ideas", "Write 5 insights"], "emoji": "🔍"},
                {"day": 4, "title": "Speed Reading", "subtopics": ["Eliminate sub-vocalization", "Use a pointer", "Peripheral vision", "Time yourself"], "emoji": "⚡"},
                {"day": 5, "title": "Retention Techniques", "subtopics": ["Spaced repetition", "Feynman technique", "Teaching others", "Quiz yourself"], "emoji": "🧠"},
                {"day": 6, "title": "Research & References", "subtopics": ["Cross-reference sources", "Check footnotes", "Related books", "Build reading list"], "emoji": "🔗"},
                {"day": 7, "title": "Review & Apply", "subtopics": ["Full book summary", "Key takeaways", "Apply one concept", "Write a review"], "emoji": "🎯"},
            ],
            "session_prompts": ["What did you read today?", "Top insight from today's reading?", "Pages / chapters completed?"]
        }

    # 7. Fitness & Health
    elif any(k in name_lower for k in ['fitness', 'gym', 'workout', 'health', 'exercise', 'weight', 'running', 'cardio', 'muscle']):
        return {
            "type": "wellness",
            "icon": "🏋️",
            "color": "#10b981",
            "category": "Fitness & Health",
            "topics": [
                {"day": 1, "title": "Upper Body & Warmup", "subtopics": ["Dynamic Warmup 5 mins", "Pushups & Upper Body Drills", "Core Activation", "Post-Workout Stretch"], "emoji": "🏋️"},
                {"day": 2, "title": "Lower Body & Mobility", "subtopics": ["Leg Warmup 5 mins", "Squats & Lunges Routine", "Hamstring & Calf Stretch", "Hydration Check"], "emoji": "🦵"},
                {"day": 3, "title": "Cardio & Stamina", "subtopics": ["Light Jog / Cycling 20 mins", "HIIT Interval Sprints", "Breathing Recovery", "Log Calories / Distance"], "emoji": "🏃"},
                {"day": 4, "title": "Core & Balance", "subtopics": ["Planks & Side Planks", "Leg Raises & Twists", "Balance Drills", "Cool Down Stretch"], "emoji": "💪"},
                {"day": 5, "title": "Active Recovery & Mobility", "subtopics": ["Full Body Mobility Routine", "Foam Rolling", "Light Walk 30 mins", "Mindful Breathing"], "emoji": "🧘"},
                {"day": 6, "title": "Full Body Conditioning", "subtopics": ["Compound Movements Circuit", "Strength Challenge", "Endurance Set", "Post-Workout Meal Log"], "emoji": "🔥"},
                {"day": 7, "title": "Progress Check & Rest", "subtopics": ["Measure Progress & Stats", "Plan Next Week Workouts", "Full Rest & Recovery", "Celebrate Consistency"], "emoji": "🎯"}
            ],
            "session_prompts": ["What workout did you complete today?", "How do your energy levels feel?", "What is your next fitness goal?"]
        }

    else:
        # Dynamic Fallback Curriculum tailored specifically using the habit name
        clean_name = habit_name.replace(" - Concepts & Theory", "").replace(" - Code & Prompts", "").replace(" - Daily Review & Log", "").replace(" - Core Practice", "").strip()
        return {
            "type": "custom",
            "icon": "🎯",
            "color": "#10b981",
            "category": f"{clean_name} Plan",
            "topics": [
                {"day": 1, "title": f"Getting Started with {clean_name}", "subtopics": [f"Set clear goals for {clean_name}", f"Research core fundamentals of {clean_name}", f"Gather tools & setup workspace", f"Complete 30-min first session"], "emoji": "🌱"},
                {"day": 2, "title": f"Building Foundation in {clean_name}", "subtopics": [f"Master core principles of {clean_name}", f"Practice fundamental techniques", f"Take structured notes & log insights", f"Complete daily hands-on practice"], "emoji": "🏗️"},
                {"day": 3, "title": f"Deepening Skill in {clean_name}", "subtopics": [f"Explore intermediate concepts", f"Apply learned skills to practical tasks", f"Review & correct common mistakes", f"Focused 45-min practice block"], "emoji": "🔍"},
                {"day": 4, "title": f"Hands-on Application & Practice", "subtopics": [f"Execute real-world {clean_name} exercises", f"Experiment with new techniques", f"Test your recall & execution speed", f"Log session notes & progress"], "emoji": "⚙️"},
                {"day": 5, "title": f"Overcoming Challenges in {clean_name}", "subtopics": [f"Identify & work on weak spots", f"Seek solutions or reference guides", f"Refine technique & consistency", f"Complete intensive practice"], "emoji": "💪"},
                {"day": 6, "title": f"Advanced {clean_name} Exploration", "subtopics": [f"Tackle complex scenarios in {clean_name}", f"Challenge yourself beyond limits", f"Produce tangible output or project", f"Share or document results"], "emoji": "🚀"},
                {"day": 7, "title": f"Review, Progress & Plan Ahead", "subtopics": [f"Review 7-day progress in {clean_name}", f"Evaluate key breakthroughs & learnings", f"Set target goals for next week", f"Celebrate milestone achievement"], "emoji": "🎉"},
            ],
            "session_prompts": [f"What did you focus on for {clean_name} today?", f"Any breakthroughs or discoveries in {clean_name}?", "What will you tackle next?"]
        }


def generate_smart_fallback_habits(goal):
    """Generates 3 clean, goal-specific habits with non-overlapping <=45 min schedules (strictly <= 1.5 hrs)."""
    clean_title = clean_goal_title(goal)
    schedule_time, _, _ = parse_time_preference(goal)
    slots = get_habit_time_slots(schedule_time)
    goal_lower = (goal or '').lower()
    
    if any(k in goal_lower for k in ['ai', 'machine learning', 'deep learning', 'ml', 'llm', 'chatgpt', 'artificial intelligence', 'prompt', 'data science']):
        return [
            {"name": f"{clean_title} - Concepts & Theory", "schedule_time": schedule_time, "start_time": slots[0][0], "end_time": slots[0][1]},
            {"name": f"{clean_title} - Code & Prompts", "schedule_time": schedule_time, "start_time": slots[1][0], "end_time": slots[1][1]},
            {"name": f"{clean_title} - Daily Review & Log", "schedule_time": schedule_time, "start_time": slots[2][0], "end_time": slots[2][1]}
        ]
    elif any(k in goal_lower for k in ['python', 'coding', 'programming', 'code', 'web', 'dev']):
        return [
            {"name": f"{clean_title} - Code Practice", "schedule_time": schedule_time, "start_time": slots[0][0], "end_time": slots[0][1]},
            {"name": f"{clean_title} - Project Building", "schedule_time": schedule_time, "start_time": slots[1][0], "end_time": slots[1][1]},
            {"name": f"{clean_title} - Debug & Log", "schedule_time": schedule_time, "start_time": slots[2][0], "end_time": slots[2][1]}
        ]
    elif any(k in goal_lower for k in ['upsc', 'ias', 'civil service', 'exam', 'gate', 'neet', 'jee', 'test', 'prepare']):
        return [
            {"name": f"{clean_title} - GS & Concept Study", "schedule_time": schedule_time, "start_time": slots[0][0], "end_time": slots[0][1]},
            {"name": f"{clean_title} - Answer Writing & MCQs", "schedule_time": schedule_time, "start_time": slots[1][0], "end_time": slots[1][1]},
            {"name": f"{clean_title} - Current Affairs Review", "schedule_time": schedule_time, "start_time": slots[2][0], "end_time": slots[2][1]}
        ]
    elif any(k in goal_lower for k in ['fit', 'gym', 'workout', 'health', 'lose', 'weight']):
        return [
            {"name": f"{clean_title} - Daily Workout", "schedule_time": schedule_time, "start_time": slots[0][0], "end_time": slots[0][1]},
            {"name": f"{clean_title} - Nutrition & Hydration", "schedule_time": schedule_time, "start_time": slots[1][0], "end_time": slots[1][1]},
            {"name": f"{clean_title} - Stretch & Recovery", "schedule_time": schedule_time, "start_time": slots[2][0], "end_time": slots[2][1]}
        ]
    else:
        return [
            {"name": f"{clean_title} - Core Practice", "schedule_time": schedule_time, "start_time": slots[0][0], "end_time": slots[0][1]},
            {"name": f"{clean_title} - Practical Application", "schedule_time": schedule_time, "start_time": slots[1][0], "end_time": slots[1][1]},
            {"name": f"{clean_title} - Daily Progress Log", "schedule_time": schedule_time, "start_time": slots[2][0], "end_time": slots[2][1]}
        ]

MOCK_TRACKER_LOGS_FILE = 'mock_db.json'

@app.route('/tracker/<habit_id>')
def habit_tracker(habit_id):
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))

    global MOCK_HABITS, MOCK_WORKOUT_LOGS

    habit = None
    if supabase:
        try:
            res = supabase.table('habits').select('*').eq('id', habit_id).eq('user_id', user['id']).execute()
            if res.data:
                habit = res.data[0]
        except Exception as e:
            print(f"Supabase habit fetch error in tracker: {e}")

    if not habit:
        habit = next((h for h in MOCK_HABITS if h['id'] == habit_id and h['user_id'] == user['id']), None)

    if not habit:
        return redirect(url_for('dashboard'))

    curriculum = generate_habit_curriculum(habit['name'])

    # Workout logs reused as generic tracker logs
    tracker_logs = [l for l in MOCK_WORKOUT_LOGS if l['habit_id'] == habit_id]
    tracker_logs_sorted = sorted(tracker_logs, key=lambda x: x['date'], reverse=True)

    created_str = habit.get('created_at', str(date.today()))
    try:
        created_date = datetime.strptime(created_str[:10], '%Y-%m-%d').date()
    except:
        created_date = date.today()

    days_since_start = (date.today() - created_date).days
    current_day_index = days_since_start % 7
    today_plan = curriculum['topics'][current_day_index]
    today_str = date.today().isoformat()
    today_log = next((l for l in tracker_logs if l['date'] == today_str), None)

    # Calculate streak
    streak = 0
    check_date = date.today()
    log_dates = {l['date'] for l in tracker_logs if l.get('exercises_done') or l.get('topic')}
    while check_date.isoformat() in log_dates:
        streak += 1
        check_date -= timedelta(days=1)

    return render_template('habit_tracker.html',
        user=user,
        habit=habit,
        curriculum=curriculum,
        today_plan=today_plan,
        tracker_logs=tracker_logs_sorted,
        today_log=today_log,
        days_since_start=days_since_start,
        today_str=today_str,
        streak=streak
    )

@app.route('/api/tracker/<habit_id>/log', methods=['POST'])
def log_tracker_session(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401

    global MOCK_WORKOUT_LOGS
    data = request.get_json(silent=True) or {}

    today_str = date.today().isoformat()
    topic = data.get('topic', '')
    subtopics_done = data.get('subtopics_done', [])
    notes = data.get('notes', '')
    mood = data.get('mood', '')
    day_number = data.get('day_number', 1)
    day_label = data.get('day_label', topic)

    MOCK_WORKOUT_LOGS = [l for l in MOCK_WORKOUT_LOGS if not (l['habit_id'] == habit_id and l['date'] == today_str)]
    new_log = {
        "id": str(uuid.uuid4()),
        "habit_id": habit_id,
        "user_id": user['id'],
        "date": today_str,
        "day_number": day_number,
        "day_label": day_label,
        "topic": topic,
        "exercises_done": subtopics_done,
        "notes": notes,
        "mood": mood,
        "logged_at": datetime.now().isoformat()
    }
    MOCK_WORKOUT_LOGS.append(new_log)

    existing = next((l for l in MOCK_LOGS if l['habit_id'] == habit_id and l['completed_date'] == today_str), None)
    if not existing:
        MOCK_LOGS.append({"id": str(uuid.uuid4()), "habit_id": habit_id, "completed_date": today_str, "completed": True})
    save_mock_db()

    return jsonify({"success": True, "log": new_log})

@app.route('/api/habits/<habit_id>/mark', methods=['POST'])
def mark_habit(habit_id):
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    today_str = date.today().isoformat()
    
    if supabase:
        try:
            res = supabase.table('habit_logs').select('*').eq('habit_id', habit_id).eq('completed_date', today_str).execute()
            
            if res.data:
                current_status = res.data[0]['completed']
                supabase.table('habit_logs').update({"completed": not current_status}).eq('id', res.data[0]['id']).execute()
                return jsonify({"completed": not current_status})
            else:
                supabase.table('habit_logs').insert({
                    "habit_id": habit_id,
                    "completed_date": today_str,
                    "completed": True
                }).execute()
                return jsonify({"completed": True})
        except Exception as e:
            print(f"DB Mark Error (Falling back to Mock): {e}")
            
    # Mock Mark
    existing = next((l for l in MOCK_LOGS if l['habit_id'] == habit_id and l['completed_date'] == today_str), None)
    if existing:
        existing['completed'] = not existing['completed']
        save_mock_db()
        return jsonify({"completed": existing['completed']})
    else:
        MOCK_LOGS.append({
            "id": str(uuid.uuid4()),
            "habit_id": habit_id,
            "completed_date": today_str,
            "completed": True
        })
        save_mock_db()
        return jsonify({"completed": True})

@app.route('/api/stats', methods=['GET'])
def get_stats():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    habit_ids = []
    logs = []
    
    if supabase:
        try:
            habits_res = supabase.table('habits').select('id').eq('user_id', user['id']).execute()
            habit_ids = [h['id'] for h in habits_res.data]
            if habit_ids:
                logs_res = supabase.table('habit_logs').select('*').in_('habit_id', habit_ids).eq('completed', True).execute()
                logs = logs_res.data
        except Exception as e:
            print(f"DB Stats Error (Falling back to Mock): {e}")
            habit_ids = [h['id'] for h in MOCK_HABITS if h['user_id'] == user['id']]
            logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
    else:
        habit_ids = [h['id'] for h in MOCK_HABITS if h['user_id'] == user['id']]
        logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
    
    if not habit_ids:
        return jsonify({
            "current_streak": 0,
            "longest_streak": 0,
            "total_completed": 0,
            "weekly_progress": [0,0,0,0,0,0,0],
            "consistency_score": 0,
            "ai_suggestion": "Try adding a small, easy habit to get started!"
        })
        
    total_completed = len(logs)
    
    dates_completed = set(log['completed_date'] for log in logs)
    sorted_dates = sorted([datetime.strptime(d, '%Y-%m-%d').date() for d in dates_completed], reverse=True)
    
    current_streak = 0
    today = date.today()
    yesterday = today - timedelta(days=1)
    
    check_date = today
    if today in sorted_dates:
        current_streak = 1
        check_date = yesterday
    elif yesterday in sorted_dates:
        check_date = yesterday
        
    for d in sorted_dates:
        if d == today and current_streak == 1:
            continue
        if d == check_date:
            current_streak += 1
            check_date -= timedelta(days=1)
        elif d < check_date:
            break
            
    longest_streak = 0
    temp_streak = 0
    prev_date = None
    
    for d in reversed(sorted_dates):
        if prev_date is None:
            temp_streak = 1
        elif d == prev_date + timedelta(days=1):
            temp_streak += 1
        else:
            temp_streak = 1
        longest_streak = max(longest_streak, temp_streak)
        prev_date = d
        
    weekly_progress = []
    for i in range(6, -1, -1):
        target_date = today - timedelta(days=i)
        count = sum(1 for log in logs if log['completed_date'] == target_date.isoformat())
        weekly_progress.append({"date": target_date.strftime('%a'), "count": count})
        
    total_completed_this_week = sum(d['count'] for d in weekly_progress)
    total_possible_this_week = len(habit_ids) * 7
    consistency_score = int((total_completed_this_week / total_possible_this_week) * 100) if total_possible_this_week > 0 else 0

    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are an AI habit coach. Generate a 1-2 sentence extremely personalized and motivational insight based on the user's data."},
                    {"role": "user", "content": f"My current streak is {current_streak}, longest is {longest_streak}. I have completed {total_completed_this_week} out of {total_possible_this_week} habits this week. Give me a short tip."}
                ]
            )
            ai_suggestions = completion.choices[0].message.content
        except Exception:
            ai_suggestions = "Keep up the momentum and stay consistent today!"
    else:
        ai_suggestions = "You are doing great! Keep up the momentum."
        if total_completed == 0:
            ai_suggestions = "Try adding a small, easy habit to get started!"
        elif current_streak == 0 and total_completed > 0:
            ai_suggestions = "You missed yesterday. Don't break the chain twice, start again today!"
    
    return jsonify({
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "total_completed": total_completed,
        "weekly_progress": weekly_progress,
        "ai_suggestion": ai_suggestions,
        "consistency_score": consistency_score
    })

@app.route('/api/report', methods=['GET'])
def generate_report():
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
        
    habits = []
    logs = []
    
    if supabase:
        try:
            habits_res = supabase.table('habits').select('*').eq('user_id', user['id']).execute()
            habits = habits_res.data
            habit_ids = [h['id'] for h in habits]
            
            if habit_ids:
                logs_res = supabase.table('habit_logs').select('*').in_('habit_id', habit_ids).eq('completed', True).execute()
                logs = logs_res.data
        except Exception as e:
            print(f"DB Report Error (Falling back to Mock): {e}")
            habits = [h for h in MOCK_HABITS if h['user_id'] == user['id']]
            habit_ids = [h['id'] for h in habits]
            logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
    else:
        habits = [h for h in MOCK_HABITS if h['user_id'] == user['id']]
        habit_ids = [h['id'] for h in habits]
        logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
        
    report_lines = [f"Consistency Report for {user['name']}", "="*40, ""]
    
    # Calculate stats per habit
    for habit in habits:
        habit_logs = [log for log in logs if log['habit_id'] == habit['id']]
        schedule = habit.get('schedule_time', 'Anytime')
        report_lines.append(f"Habit: {habit['name']} (Schedule: {schedule})")
        report_lines.append(f"Total Completed: {len(habit_logs)} times")
        report_lines.append("-" * 20)
        
    report_text = "\n".join(report_lines)
    
    from flask import Response
    return Response(
        report_text,
        mimetype="text/plain",
        headers={"Content-disposition": "attachment; filename=consistency_report.txt"}
    )

@app.route('/api/heatmap', methods=['GET'])
def get_heatmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    logs = []
    if supabase:
        try:
            habits_res = supabase.table('habits').select('id').eq('user_id', user['id']).execute()
            habit_ids = [h['id'] for h in habits_res.data]
            if habit_ids:
                logs_res = supabase.table('habit_logs').select('completed_date').in_('habit_id', habit_ids).eq('completed', True).execute()
                logs = logs_res.data
        except Exception as e:
            print(f"DB Heatmap Error (Falling back to Mock): {e}")
            habit_ids = [h['id'] for h in MOCK_HABITS if h['user_id'] == user['id']]
            logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
    else:
        habit_ids = [h['id'] for h in MOCK_HABITS if h['user_id'] == user['id']]
        logs = [l for l in MOCK_LOGS if l['habit_id'] in habit_ids and l['completed']]
        
    heatmap_data = {}
    for log in logs:
        date_str = log['completed_date']
        heatmap_data[date_str] = heatmap_data.get(date_str, 0) + 1
        
    return jsonify(heatmap_data)


def generate_smart_chat_fallback(message, user):
    """Fallback responses when OpenAI API is unavailable or quota is exceeded."""
    msg = (message or '').lower()
    name = user.get('name', 'Friend') if user else 'Friend'
    
    if any(k in msg for k in ['streak', 'missed', 'skip', 'failed', 'broke']):
        return f"Don't worry, {name}! Missing a day happens. The key is never missing twice—get back on track today and keep your momentum going!"
    elif any(k in msg for k in ['motivation', 'lazy', 'tired', 'hard', 'unmotivated']):
        return f"Remember why you started, {name}! Action creates motivation, not the other way around. Pick one 2-minute habit and do it right now."
    elif any(k in msg for k in ['plan', 'routine', 'schedule', 'time', 'morning', 'night']):
        return f"Consistency is built on predictable routines. Anchor your habits to existing daily triggers like morning coffee or bedtime."
    elif any(k in msg for k in ['goal', 'target', 'habit', 'create', 'build']):
        return f"Make your habits micro-small so they are effortless to complete! Focus on consistency first, then scale up."
    else:
        return f"Stay consistent today, {name}! Small daily actions compounded over time lead to incredible long-term results."

@app.route('/api/chat', methods=['POST'])
def chat():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    data = request.get_json(silent=True) or {}
    message = data.get('message', '').strip()
    
    if not openai_client:
        return jsonify({"response": generate_smart_chat_fallback(message, user)})
        
    try:
        completion = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {"role": "system", "content": "You are a highly motivating AI productivity coach inside the 'Consistency Tracker' app. Give short, punchy, and highly encouraging advice (2-3 sentences max)."},
                {"role": "user", "content": message}
            ]
        )
        
        response = completion.choices[0].message.content
        return jsonify({"response": response})
    except Exception as e:
        print(f"OpenAI Chat Error (using fallback): {e}")
        return jsonify({"response": generate_smart_chat_fallback(message, user)})


@app.route('/api/ai/generate-habits', methods=['POST'])
def ai_generate_habits():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.get_json() or {}
    goal = data.get('goal', 'Improve daily productivity and health').strip()
    if not goal:
        goal = 'Improve daily productivity and health'
    
    generated_habits = []
    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": 'You are an expert habit formation coach. Given user goal instructions and time availability (e.g. "learn ai in 30 days i free in evening"), design 3 structured, actionable daily habits tailored to the goal and user schedule. Return JSON strictly in format: {"habits": [{"name": "Habit Name", "schedule_time": "Evening", "start_time": "18:30", "end_time": "19:30"}]}'},
                    {"role": "user", "content": f"Goal and Schedule Constraints: {goal}"}
                ]
            )
            result = json.loads(completion.choices[0].message.content)
            generated_habits = result.get('habits', [])
        except Exception as e:
            print(f"AI Habit Gen OpenAI Error (using smart fallback): {e}")
            generated_habits = generate_smart_fallback_habits(goal)
    else:
        generated_habits = generate_smart_fallback_habits(goal)

        
    # Auto save to DB or mock with strictly <=45 min time slots
    schedule_pref, _, _ = parse_time_preference(goal)
    default_slots = get_habit_time_slots(schedule_pref)

    saved_habits = []
    for idx, h in enumerate(generated_habits):
        habit_name = h.get('name', 'New AI Habit')
        schedule = h.get('schedule_time', schedule_pref)
        start_time = h.get('start_time')
        end_time = h.get('end_time')
        
        # Fallback to predefined <=45 min slots if missing or invalid
        if not start_time or not end_time or start_time == end_time:
            slot = default_slots[idx % len(default_slots)]
            start_time, end_time = slot[0], slot[1]
        
        inserted = False
        if supabase:
            try:
                res = supabase.table('habits').insert({
                    'user_id': user['id'],
                    'name': habit_name,
                    'schedule_time': schedule,
                    'start_time': start_time,
                    'end_time': end_time
                }).execute()
                if res.data:
                    saved_habits.append(res.data[0])
                    inserted = True
            except Exception as e:
                print(f"DB Error inserting AI habit (falling back to Mock): {e}")
        
        if not inserted:
            mock_item = {
                'id': str(uuid.uuid4()),
                'user_id': user['id'],
                'name': habit_name,
                'schedule_time': schedule,
                'start_time': start_time,
                'end_time': end_time,
                'created_at': datetime.now().isoformat()
            }
            MOCK_HABITS.append(mock_item)
            saved_habits.append(mock_item)
            
    save_mock_db()
            
    return jsonify({"success": True, "habits": saved_habits, "goal": goal})

@app.route('/api/ai/coach-advice', methods=['POST'])
def ai_coach_advice():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.get_json() or {}
    question = data.get('question', 'How can I stay consistent?')
    
    advice = ""
    if openai_client:
        try:
            completion = openai_client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are an elite AI Life Coach specializing in habit loops, atomic habits, and peak human performance. Provide inspiring, actionable, 3-bullet advice."},
                    {"role": "user", "content": f"User Name: {user.get('name')}. Question: {question}"}
                ]
            )
            advice = completion.choices[0].message.content
        except Exception as e:
            advice = "1. Start small with 2-minute habits.\n2. Stack new habits onto existing routines.\n3. Track your streak daily!"
    else:
        advice = "1. **Focus on identity**: Act like the person you want to become.\n2. **Never miss twice**: If you skip a day, recover immediately.\n3. **Environment design**: Make good habits obvious and frictionless."

    return jsonify({"advice": advice})


# --- ROADMAP & STUDY MOCK ---
import os, json
MOCK_ROADMAPS_FILE = 'mock_roadmaps.json'
if os.path.exists(MOCK_ROADMAPS_FILE):
    with open(MOCK_ROADMAPS_FILE, 'r') as f:
        MOCK_USER_ROADMAPS = json.load(f)
else:
    MOCK_USER_ROADMAPS = {}

def save_mock_roadmaps():
    with open(MOCK_ROADMAPS_FILE, 'w') as f:
        json.dump(MOCK_USER_ROADMAPS, f)

@app.route('/roadmap')
def roadmap_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
    return render_template('roadmap.html', user=user)

@app.route('/study')
def study_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
    
    force_new = request.args.get('new') == 'true'
    roadmap = None if force_new else MOCK_USER_ROADMAPS.get(user['id'])
        
    return render_template('study.html', user=user, roadmap=roadmap)

@app.route('/invoice')
def invoice_page():
    user = get_current_user()
    if not user:
        return redirect(url_for('index'))
    
    invoice_data = {
        "invoice_number": "INV-2026-8942",
        "date": "August 19, 2026",
        "due_date": "September 18, 2026",
        "status": "PAID",
        "payment_method": "Visa ending in 4242",
        "transaction_id": "TXN-9842107743",
        "company": {
            "name": "Consistency Tracker Inc.",
            "subtitle": "AI Life & Habit OS",
            "address": "100 Innovation Way, Suite 400, San Francisco, CA 94105",
            "email": "billing@consistency.ai",
            "phone": "+1 (800) 555-0199",
            "tax_id": "US-987654321"
        },
        "customer": {
            "name": user.get('name', 'Valued Customer'),
            "email": user.get('email', 'customer@example.com'),
            "address": "418 Karambakkudi, Pudukkottai 622304, TN",
            "phone": "+91 98765 43210"
        },
        "items": [
            {
                "description": "Consistency Tracker Pro OS - Annual Subscription",
                "category": "Software / SaaS",
                "qty": 1,
                "unit_price": 149.00,
                "amount": 149.00
            },
            {
                "description": "AI Personal Life Coach & Habit Generator Add-on",
                "category": "AI Services",
                "qty": 1,
                "unit_price": 49.00,
                "amount": 49.00
            },
            {
                "description": "Priority Cloud Heatmap Analytics & Backup",
                "category": "Infrastructure",
                "qty": 12,
                "unit_price": 2.50,
                "amount": 30.00
            }
        ],
        "subtotal": 228.00,
        "tax": 18.24,
        "discount": 20.00,
        "total": 226.24
    }
    
    return render_template('invoice.html', user=user, invoice=invoice_data)


@app.route('/api/roadmap/generate', methods=['POST'])
def generate_roadmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
    
    data = request.get_json(silent=True) or {}
    topic = data.get('topic', 'General Learning')
    duration = data.get('duration', '1 month')
    
    try:
        if not openai_client:
            raise Exception("OpenAI API key not configured")
            
        completion = openai_client.chat.completions.create(
            model="gpt-4o-mini",
            response_format={ "type": "json_object" },
            messages=[
                {"role": "system", "content": 'You are an expert curriculum designer. Output a roadmap strictly in this JSON format: {"title": "String", "modules": [{"id": "m1", "title": "Module 1 - Topic", "weeks": [{"title": "Day/Week X", "tasks": [{"id": "uuid", "title": "Task Name", "completed": false}]}]}]}'},
                {"role": "user", "content": f"Create a comprehensive learning roadmap for: {topic}. The total duration is {duration}. Structure the timeline (e.g., daily or weekly) appropriately based on the duration to give actionable tasks for the user to achieve the work."}
            ]
        )
        
        roadmap_json_str = completion.choices[0].message.content
    except Exception as e:
        print(f"OpenAI Roadmap Error (using smart fallback): {e}")
        # MOCK FALLBACK IF OPENAI FAILS OR NOT CONFIGURED
        import json
        roadmap_json_str = json.dumps({
            "title": f"Mastering {topic} in {duration}",
            "modules": [
                {
                    "id": "m1",
                    "title": "Phase 1: Foundations",
                    "weeks": [
                        {
                            "title": "Week 1",
                            "tasks": [
                                {"title": f"Introduction to {topic}", "completed": False},
                                {"title": "Setup development environment", "completed": False},
                                {"title": "Basic syntax and rules", "completed": False}
                            ]
                        }
                    ]
                },
                {
                    "id": "m2",
                    "title": "Phase 2: Intermediate Concepts",
                    "weeks": [
                        {
                            "title": "Week 2",
                            "tasks": [
                                {"title": "Deep dive into core mechanics", "completed": False},
                                {"title": "Build a mini project", "completed": False}
                            ]
                        }
                    ]
                }
            ]
        })
        
    try:
        import json
        import uuid
        roadmap_data = json.loads(roadmap_json_str)
        
        # Ensure UUIDs for tasks if AI didn't generate proper ones
        for i, m in enumerate(roadmap_data.get('modules', [])):
            if not m.get('id'): m['id'] = f"m{i}"
            for w in m.get('weeks', []):
                for t in w.get('tasks', []):
                    if not t.get('id'):
                        t['id'] = str(uuid.uuid4())
                    t['completed'] = False
                    
        return jsonify(roadmap_data)
    except Exception as e:
        print(f"JSON Parse Error: {e}")
        return jsonify({"error": "Failed to generate roadmap"}), 500

@app.route('/api/roadmap/confirm', methods=['POST'])
def confirm_roadmap():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    data = request.get_json(silent=True) or {}
    if not data or not data.get('roadmap'):
        return jsonify({"error": "Invalid data"}), 400
        
    MOCK_USER_ROADMAPS[user['id']] = data['roadmap']
    save_mock_roadmaps()
    
    return jsonify({"success": True, "redirect": url_for('study_page')})

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=True)


