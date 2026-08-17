import os
from dotenv import load_dotenv
from openai import OpenAI
import json

load_dotenv()
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))

try:
    completion = client.chat.completions.create(
        model="gpt-4o-mini",
        response_format={ "type": "json_object" },
        messages=[
            {"role": "system", "content": 'You are an expert curriculum designer. Output a roadmap strictly in this JSON format: {"title": "String", "modules": [{"id": "m1", "title": "Module 1 - Topic", "weeks": [{"title": "Day/Week X", "tasks": [{"id": "uuid", "title": "Task Name", "completed": false}]}]}]}'},
            {"role": "user", "content": "Create a comprehensive learning roadmap for: Python. The total duration is 1 month."}
        ]
    )
    print("SUCCESS")
    print(completion.choices[0].message.content)
except Exception as e:
    print(f"ERROR: {e}")
