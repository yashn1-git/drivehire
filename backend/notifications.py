import os, smtplib, email.utils
from email.mime.text import MIMEText
import requests
from pywebpush import webpush, WebPushException
import sqlite3
from pathlib import Path

BASE = Path(__file__).parent
DB_PATH = BASE / "data" / "jobs.db"

def send_email_md(markdown_text: str, subject: str):
    host = os.getenv("SMTP_HOST"); port = int(os.getenv("SMTP_PORT","587"))
    user = os.getenv("SMTP_USER"); pwd = os.getenv("SMTP_PASS")
    sender = os.getenv("EMAIL_FROM"); tos = os.getenv("EMAIL_TO","").split(",")
    if not (host and user and pwd and sender and tos):
        return False
    msg = MIMEText(markdown_text, _subtype="markdown", _charset="utf-8")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(tos)
    with smtplib.SMTP(host, port) as s:
        s.starttls()
        s.login(user, pwd)
        s.sendmail(sender, tos, msg.as_string())
    return True

def send_slack_text(text: str):
    hook = os.getenv("SLACK_WEBHOOK")
    if not hook: return False
    try:
        requests.post(hook, headers={"Content-Type":"application/json"}, json={"text": text}, timeout=20)
        return True
    except Exception:
        return False

def push_to_all_subscribers(message: str):
    public_key = os.getenv("VAPID_PUBLIC_KEY")
    private_key = os.getenv("VAPID_PRIVATE_KEY")
    sub_claim = os.getenv("VAPID_CLAIMS_SUB","mailto:admin@example.com")
    if not (public_key and private_key):
        return False

    con = sqlite3.connect(DB_PATH)
    rows = con.execute("SELECT endpoint,p256dh,auth FROM push_subscriptions").fetchall()

    for endpoint, p256dh, auth in rows:
        try:
            webpush(
                subscription_info={
                    "endpoint": endpoint,
                    "keys": {"p256dh": p256dh, "auth": auth}
                },
                data=message,
                vapid_private_key=private_key,
                vapid_claims={"sub": sub_claim},
                vapid_public_key=public_key,
            )
        except WebPushException:
            pass
    return True
