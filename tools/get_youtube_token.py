"""Run this ONCE on your own computer to let the agent upload to your YouTube channel.

1. pip install google-auth-oauthlib
2. Put the client_secret.json you downloaded from Google Cloud next to this file
3. python get_youtube_token.py
4. A browser opens → choose your channel → Allow
5. Copy the three printed values into your GitHub repo secrets
"""
import json

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",           # post Shorts
    "https://www.googleapis.com/auth/youtube.readonly",         # read your videos' stats
    "https://www.googleapis.com/auth/yt-analytics.readonly",    # audience countries / age / gender
]

flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
info = json.load(open("client_secret.json"))
app = info.get("installed") or info.get("web")

print("\n✅ Success! Add these 3 secrets to GitHub (Settings → Secrets and variables → Actions):\n")
print(f"YT_CLIENT_ID      = {app['client_id']}")
print(f"YT_CLIENT_SECRET  = {app['client_secret']}")
print(f"YT_REFRESH_TOKEN  = {creds.refresh_token}")
