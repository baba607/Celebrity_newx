#!/usr/bin/env python3
"""Post the first comment on the video (engagement question) where the
platform supports it. Best-effort: failure never fails the run.
"""
import os

CTA_QUESTION = "आपको क्या लगता है, इस खबर का असली असर क्या होगा? कमेंट में बताइए।"


def comment_youtube(video_id, text=CTA_QUESTION):
    if not video_id or video_id == "dry-run":
        return None
    try:
        from googleapiclient.discovery import build
        from google.oauth2.credentials import Credentials
        creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"],
                            token_uri="https://oauth2.googleapis.com/token",
                            client_id=os.environ["YT_CLIENT_ID"],
                            client_secret=os.environ["YT_CLIENT_SECRET"])
        yt = build("youtube", "v3", credentials=creds)
        resp = yt.commentThreads().insert(part="snippet", body={
            "snippet": {"videoId": video_id,
                        "topLevelComment": {"snippet": {"textOriginal": text}}}}).execute()
        return resp.get("id")
    except Exception as e:  # noqa: BLE001
        print(f"[comment] YouTube comment failed: {e}")
        return None


def comment_facebook(post_id, text=CTA_QUESTION):
    if not post_id or post_id == "dry-run":
        return None
    try:
        import requests
        r = requests.post(
            f"https://graph.facebook.com/v21.0/{post_id}/comments",
            data={"message": text,
                  "access_token": os.environ["FB_PAGE_ACCESS_TOKEN"]}, timeout=30)
        r.raise_for_status()
        return r.json().get("id")
    except Exception as e:  # noqa: BLE001
        print(f"[comment] Facebook comment failed: {e}")
        return None


def post_first_comments(ids, question=CTA_QUESTION):
    out = {}
    if ids.get("youtube"):
        out["youtube"] = comment_youtube(ids["youtube"], question)
    if ids.get("facebook"):
        out["facebook"] = comment_facebook(ids["facebook"], question)
    print(f"[comment] first comments: {out}")
    return out


if __name__ == "__main__":
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", default="{}")
    a = ap.parse_args()
    post_first_comments(json.loads(a.ids))
