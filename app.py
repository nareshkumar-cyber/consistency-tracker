import os
from datetime import datetime, date, timedelta
from flask import Flask, render_template, redirect, url_for, session, request, jsonify
from authlib.integrations.flask_client import OAuth
from supabase import create_client, Client
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "super_secret_fallback_key")
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'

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

@app.route('/login')
def login():
    redirect_uri = url_for('authorize', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)

@app.route('/authorize')
def authorize():
    try:
        token = oauth.google.authorize_access_token()
        user_info = token.get('userinfo')
        if not user_info:
            # Fallback if userinfo is not in token
            resp = oauth.google.get('https://openidconnect.googleapis.com/v1/userinfo', token=token)
            user_info = resp.json()
            
        email = user_info.get('email')
        name = user_info.get('name') or email.split('@')[0]
        
        # Sync with Supabase Users table
        if supabase:
            try:
                # Check if user exists
                res = supabase.table('users').select('*').eq('email', email).execute()
                if not res.data:
                    # Create user
                    new_user = supabase.table('users').insert({"email": email, "name": name}).execute()
                    user_record = new_user.data[0]
                else:
                    user_record = res.data[0]
                    
                session['user'] = user_record
            except Exception as db_err:
                print(f"Database error during sync: {db_err}", flush=True)
                session['user'] = {"id": "mock-id", "email": email, "name": name}
            
        else:
            # Mock session if no db
            session['user'] = {"id": "mock-id", "email": email, "name": name}
            
        return redirect(url_for('dashboard'))
    except Exception as e:
        print(f"Error during authorization: {e}", flush=True)
        return redirect(url_for('index'))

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
MOCK_HABITS = []
MOCK_LOGS = []

@app.route('/api/habits', methods=['GET', 'POST'])
def handle_habits():
    user = get_current_user()
    if not user:
        return jsonify({"error": "Unauthorized"}), 401
        
    global MOCK_HABITS, MOCK_LOGS

    if request.method == 'POST':
        data = request.json
        name = data.get('name')
        schedule_time = data.get('schedule_time', 'Anytime')
        start_date = data.get('start_date')
        end_date = data.get('end_date')
        if not name:
            return jsonify({"error": "Name is required"}), 400
            
        insert_data = {
            "user_id": user['id'], 
            "name": name, 
            "schedule_time": schedule_time,
            "start_date": start_date,
            "end_date": end_date
        }
            
        if supabase:
            try:
                res = supabase.table('habits').insert(insert_data).execute()
                return jsonify(res.data[0]), 201
            except Exception as e:
                print(f"DB Insert Error (Falling back to Mock): {e}")
                
        # Mock insert
        new_habit = {**insert_data, "id": str(uuid.uuid4()), "created_at": str(datetime.now())}
        MOCK_HABITS.append(new_habit)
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
        return jsonify({"completed": existing['completed']})
    else:
        MOCK_LOGS.append({
            "id": str(uuid.uuid4()),
            "habit_id": habit_id,
            "completed_date": today_str,
            "completed": True
        })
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

    ai_suggestions = "You are doing great! Keep up the momentum."
    if total_completed == 0:
        ai_suggestions = "Try adding a small, easy habit to get started!"
    elif current_streak == 0 and total_completed > 0:
        ai_suggestions = "You missed yesterday. Don't break the chain twice, start again today!"
        
    current_hour = datetime.now().hour
    if current_hour < 12:
        ai_suggestions += " 🌅 Morning Plan: Knock out high-priority habits early while your energy is fresh."
    elif current_hour < 17:
        ai_suggestions += " ☀️ Afternoon Plan: Push through the slump. Complete quick, low-friction habits now."
    else:
        ai_suggestions += " 🌙 Evening Plan: Wind down and check off any remaining light habits before tomorrow."
    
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

if __name__ == '__main__':
    app.run(debug=True, port=5000)
