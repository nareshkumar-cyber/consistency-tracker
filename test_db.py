import os
from supabase import create_client

SUPABASE_URL = "https://lepcfmibisvqoizynwwv.supabase.co"
SUPABASE_KEY = "sb_publishable_o9mi2ASRWxo5AcjxtJfnIw_cZmDqOmv"
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

try:
    res = supabase.table('users').select('*').limit(1).execute()
    print("Users table exists! Data:", res.data)
except Exception as e:
    print("Error:", e)
