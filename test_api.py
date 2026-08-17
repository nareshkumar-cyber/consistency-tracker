import requests
session_cookie = "eyJ1c2VyIjp7ImVtYWlsIjoiZ3Vlc3RAZXhhbXBsZS5jb20iLCJpZCI6IjhkYmZmMDQzLWNkYjEtNTc4OS1hODZmLTU3NWZjMDg0NTgzYSIsIm5hbWUiOiJHdWVzdCBVc2VyIn19.alUNrw.-AvSIaMOF708QGvl3gIzJluHl5Y"
cookies = {'session': session_cookie}
res = requests.post('http://localhost:5000/api/roadmap/generate', json={'topic':'Python','duration':'1 month'}, cookies=cookies)
print(res.status_code)
print(res.text)
