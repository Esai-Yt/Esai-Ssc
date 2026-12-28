"""YouTube upload with OAuth refresh token (secrets: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN)."""
from __future__ import annotations

import time
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from . import config, log

LOG = log.get("youtube")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]


def _client():
    creds = Credentials(
        token=None,
        refresh_token=config.env("YT_REFRESH_TOKEN"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=config.env("YT_CLIENT_ID"),
        client_secret=config.env("YT_CLIENT_SECRET"),
    )
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(path: Path, title: str, description: str, tags: list[str], privacy: str,
           thumbnail: Path | None = None) -> str:
    yt = _client()
    cfg = config.settings()["youtube"]
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags[:30],
            "categoryId": cfg["category_id"],
            "defaultLanguage": "hi",
            "defaultAudioLanguage": "hi",
        },
        "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": cfg["made_for_kids"],
                   # honest AI disclosure (AI voice + generated slides) keeps the channel policy-safe
                   "containsSyntheticMedia": cfg.get("synthetic_disclosure", True)},
    }
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk(num_retries=5)
        if status:
            LOG.info("Upload %d%%", int(status.progress() * 100))
    video_id = response["id"]
    LOG.info("Uploaded: https://youtu.be/%s", video_id)
    if thumbnail:
        try:
            yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumbnail))).execute()
        except Exception as e:  # noqa: BLE001  (needs a verified channel; optional)
            LOG.warning("Thumbnail not set: %s", e)
    return video_id


def recent_stats(limit: int = 30) -> list[dict]:
    """Views/likes of the channel's latest uploads, for the self-upgrade loop."""
    yt = _client()
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=min(limit, 50)).execute()
    ids = [i["contentDetails"]["videoId"] for i in items.get("items", [])]
    if not ids:
        return []
    vids = yt.videos().list(part="snippet,statistics", id=",".join(ids)).execute()
    return [
        {"id": v["id"], "title": v["snippet"]["title"], "tags": v["snippet"].get("tags", []),
         "published": v["snippet"].get("publishedAt", ""),
         "views": int(v["statistics"].get("viewCount", 0)), "likes": int(v["statistics"].get("likeCount", 0)),
         "comments": int(v["statistics"].get("commentCount", 0))}
        for v in vids.get("items", [])
    ]


def channel_stats() -> dict:
    """Subscribers, total views and video count of the channel."""
    st = _client().channels().list(part="statistics", mine=True).execute()["items"][0]["statistics"]
    return {k: int(st.get(k, 0)) for k in ("subscriberCount", "viewCount", "videoCount")}


def add_to_playlist(video_id: str, title: str, description: str, cache: dict) -> None:
    """Find or create a playlist by title (cached in state) and add the video.
    Needs the refresh token to include the youtube (or youtube.force-ssl) scope;
    if it only has upload scope this logs a warning and the upload still counts."""
    try:
        yt = _client()
        pid = cache.get(title)
        if not pid:
            page = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
            pid = next((p["id"] for p in page.get("items", []) if p["snippet"]["title"] == title), None)
        if not pid:
            pid = yt.playlists().insert(part="snippet,status", body={
                "snippet": {"title": title, "description": description, "defaultLanguage": "hi"},
                "status": {"privacyStatus": "public"},
            }).execute()["id"]
            LOG.info("Created playlist: %s", title)
        cache[title] = pid
        body = {"snippet": {"playlistId": pid, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}
        for attempt in range(4):
            try:
                yt.playlistItems().insert(part="snippet", body=body).execute()
                break
            except HttpError as e:
                # 409 = new playlist / fresh upload not ready on YouTube's side yet: wait and retry
                if e.resp.status != 409 or attempt == 3:
                    raise
                time.sleep(15 * (attempt + 1))
        LOG.info("Added to playlist: %s", title)
    except Exception as e:  # noqa: BLE001
        LOG.warning("Playlist step skipped (%s): %s", title, e)


def teacher_trends(names: list[str], cache: dict, days: int = 3) -> list[dict]:
    """Latest video titles from famous SSC teachers' channels.
    Channel ids are looked up once (search, 100 quota units) and cached in state;
    after that each teacher costs ~2 quota units a night."""
    from datetime import datetime, timedelta, timezone

    yt = _client()
    since = datetime.now(timezone.utc) - timedelta(days=days)
    found = []
    for name in names:
        try:
            cid = cache.get(name)
            if not cid:
                res = yt.search().list(part="snippet", q=name, type="channel", maxResults=1).execute()
                if not res.get("items"):
                    continue
                cid = cache[name] = res["items"][0]["snippet"]["channelId"]
            uploads = "UU" + cid[2:]
            items = yt.playlistItems().list(part="snippet", playlistId=uploads, maxResults=10).execute()
            for it in items.get("items", []):
                sn = it["snippet"]
                if datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00")) >= since:
                    found.append({"teacher": name, "title": sn["title"]})
        except Exception as e:  # noqa: BLE001
            LOG.warning("Teacher %s skipped: %s", name, e)
    return found
