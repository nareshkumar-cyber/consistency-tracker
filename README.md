# Consistency Tracker

A beautiful, full-stack web application designed to help users build daily habits, maintain streaks, and stay motivated. Built with Flask, Supabase, and plain HTML/CSS/JS with modern glassmorphism aesthetics.

## Features
- **Google OAuth Login**: Secure authentication.
- **Habit Tracking**: Create unlimited habits and mark them done daily.
- **Advanced Streaks**: Calculates current and longest global streaks.
- **Dashboard Analytics**: Visualize weekly progress with Chart.js.
- **AI Suggestions**: Provides dynamic text based on your recent activity.
- **Gamification**: Badges unlock at 7, 30, and 100-day streaks.
- **Responsive & Modern UI**: Dark-mode default, rich colors, smooth animations.

## Setup Instructions

### 1. Prerequisites
- Python 3.8+
- A Supabase Project (https://supabase.com)
- Google Cloud Console Project (for OAuth Credentials)

### 2. Database Setup
1. Go to your Supabase project.
2. Open the **SQL Editor**.
3. Copy the contents of `schema.sql` and run it to create the necessary tables and indexes.

### 3. Google OAuth Setup
1. Go to [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project.
3. Go to **APIs & Services -> Credentials**.
4. Create an OAuth Client ID (Web Application).
5. Set Authorized Redirect URIs to: `http://localhost:5000/authorize`
6. Save your **Client ID** and **Client Secret**.

### 4. Environment Variables
1. Rename `.env.example` to `.env`.
2. Fill in the values:
   - `FLASK_SECRET_KEY`: Any random string.
   - `SUPABASE_URL`: Your Supabase Project URL.
   - `SUPABASE_KEY`: Your Supabase `anon` public key.
   - `GOOGLE_CLIENT_ID`: From Google Cloud.
   - `GOOGLE_CLIENT_SECRET`: From Google Cloud.

### 5. Running the App
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the Flask development server:
   ```bash
   python app.py
   ```
3. Open your browser and navigate to `http://localhost:5000`.

## Hackathon Bonuses Included
- Clean, production-ready structure.
- Stunning UI bound to impress judges.
- "Export Report" frontend logic stubbed out.
- Gamification and AI-like insights implemented.
