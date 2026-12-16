-- Run this in your Supabase SQL Editor

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Create Users Table
CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    password_hash TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now())
);

-- Create Habits Table
CREATE TABLE IF NOT EXISTS habits (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    schedule_time TEXT DEFAULT 'Anytime',
    start_time TIME,
    end_time TIME,
    start_date DATE,
    end_date DATE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now())
);

-- Backfill columns for databases created before these columns existed.
-- Safe to run repeatedly; existing user and habit rows are preserved.
ALTER TABLE public.users
ADD COLUMN IF NOT EXISTS password_hash TEXT;

ALTER TABLE public.habits
ADD COLUMN IF NOT EXISTS start_time TIME,
ADD COLUMN IF NOT EXISTS end_time TIME;

-- Create Habit Logs Table
CREATE TABLE IF NOT EXISTS habit_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    habit_id UUID REFERENCES habits(id) ON DELETE CASCADE,
    completed_date DATE NOT NULL,
    completed BOOLEAN DEFAULT TRUE,
    UNIQUE(habit_id, completed_date)
);

-- Session / workout tracker logs (used by /workout and /tracker pages)
CREATE TABLE IF NOT EXISTS public.workout_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    habit_id UUID NOT NULL REFERENCES public.habits(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    log_date DATE NOT NULL DEFAULT CURRENT_DATE,
    day_number INTEGER,
    day_label TEXT,
    topic TEXT,
    exercises_done JSONB NOT NULL DEFAULT '[]'::jsonb,
    notes TEXT,
    mood TEXT,
    logged_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now()),
    UNIQUE(habit_id, log_date)
);

-- Saved AI roadmaps (used by /study)
CREATE TABLE IF NOT EXISTS public.roadmaps (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    roadmap JSONB NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT timezone('utc'::text, now())
);

-- Create indexes for performance
CREATE INDEX IF NOT EXISTS idx_habits_user_id ON habits(user_id);
CREATE INDEX IF NOT EXISTS idx_habit_logs_habit_id ON habit_logs(habit_id);
CREATE INDEX IF NOT EXISTS idx_habit_logs_date ON habit_logs(completed_date);
CREATE INDEX IF NOT EXISTS idx_workout_logs_habit_id ON public.workout_logs(habit_id);
CREATE INDEX IF NOT EXISTS idx_workout_logs_user_id ON public.workout_logs(user_id);

-- ---------------------------------------------------------------------------
-- Access model (read this)
-- ---------------------------------------------------------------------------
-- The Flask backend talks to Supabase with a server-side key. Use the
-- service-role key (SUPABASE_SERVICE_ROLE_KEY) so Row Level Security can stay
-- enabled without opening the tables to the public. If you only configure the
-- publishable/anon key, these tables must not have RLS enabled (the default for
-- tables created from the SQL editor) or you must add policies for every
-- operation the app performs.
--
-- The Supabase key must only ever live in server-side environment variables.
-- Never place it in templates, static files or client-side JavaScript.
