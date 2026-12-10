"""One explicitly selected, prewritten post at a time. No automatic POST retries."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CHANNEL_ID = "UCHHKO-Vj6OZ0AGkHNsNA5kw"
META_VERSION = "v27.0"
MAX_VIDEO_BYTES = 80 * 1024 * 1024


class PublishError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


API = urllib.request.build_opener(NoRedirect)


def required(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise PublishError(f"Missing setting: {name}")
    return value


def https_url(value):
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise PublishError("Expected an HTTPS URL")
    return value


def request(url, *, query=None, form=None, payload=None, body=None, headers=None, method=None):
    if query:
        url += "?" + urllib.parse.urlencode(query)
    headers = dict(headers or {})
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with API.open(req, timeout=90) as response:
            raw = response.read()
            return (json.loads(raw) if raw else {}), response.headers
    except urllib.error.HTTPError as exc:
        code = ""
        try:
            err = json.loads(exc.read()).get("error", {})
            if isinstance(err, dict):
                number = err.get("code")
                if isinstance(number, int):
                    code = f" (provider code {number})"
        except (ValueError, OSError):
            pass
        raise PublishError(f"API returned HTTP {exc.code}{code}") from None
    except (OSError, ValueError):
        raise PublishError("API request or response failed; check the account before retrying publication") from None


def graph(host, token, path, *, query=None, form=None):
    return request(
        f"https://{host}/{path}",
        query=query,
        form=form,
        headers={"Authorization": f"Bearer {token}"},
    )[0]


def wait_for(read, ready, failed, label, attempts=36):
    for attempt in range(attempts):
        value = read()
        if ready(value):
            return value
        if failed(value):
            raise PublishError(f"{label} failed on the platform")
        if attempt + 1 < attempts:
            time.sleep(5)
    raise PublishError(f"{label} is still unconfirmed; inspect the platform before retrying")


def get_manifest(path, platform):
    path = Path(path)
    root = Path("social/posts").resolve()
    if path.suffix != ".json" or not path.resolve().is_relative_to(root):
        raise PublishError("Choose a manifest under social/posts/")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["kind"] not in ("video", "image"):
        raise PublishError("kind must be video or image")
    if platform == "youtube" and data["kind"] != "video":
        raise PublishError("YouTube accepts the video slot only")
    https_url(data["media_url"])
    topic_url = https_url(data["detail_url"])
    if urllib.parse.urlsplit(topic_url).path.rstrip("/") == "":
        raise PublishError("Use the actual topic page, not the home page")
    body = data["captions"][platform]
    if not isinstance(body, str) or not body.strip():
        raise PublishError("Missing platform caption")
    if platform == "youtube" and (
        type(data.get("made_for_kids")) is not bool or not data.get("youtube_title")
    ):
        raise PublishError("Provide a YouTube title and explicit made_for_kids boolean")
    if platform == "threads" and len(body) > 500:
        raise PublishError("The Threads caption exceeds 500 characters")
    return data


def threads_client():
    token = required("THREADS_ACCESS_TOKEN")
    host = "graph.threads.net"

    def api(path, **kwargs):
        return graph(host, token, path, **kwargs)

    me = api("me", query={"fields": "id,username"})
    if me.get("username", "").lower() != required("THREADS_USERNAME").lstrip("@").lower():
        raise PublishError("Threads connection does not match the intended account")
    return api


def publish_threads(api, post, result):
    def publish(fields, media=False):
        container = api("me/threads", form=fields)["id"]
        if media:
            wait_for(
                lambda: api(container, query={"fields": "status"}),
                lambda r: r.get("status") == "FINISHED",
                lambda r: r.get("status") in {"ERROR", "EXPIRED"},
                "Threads media processing",
            )
        return api("me/threads_publish", form={"creation_id": container})["id"]

    video = post["kind"] == "video"
    post_id = publish(
        {
            "text": post["captions"]["threads"],
            "media_type": "VIDEO" if video else "IMAGE",
            "video_url" if video else "image_url": post["media_url"],
        },
        media=True,
    )
    result["public_url"] = https_url(api(post_id, query={"fields": "permalink"})["permalink"])
    reply_id = publish({"text": post["detail_url"], "media_type": "TEXT", "reply_to_id": post_id})
    reply = api(reply_id, query={"fields": "permalink,text"})
    if post["detail_url"] not in reply.get("text", ""):
        raise PublishError("Threads topic link could not be verified in the reply")
    result["reply_url"] = https_url(reply["permalink"])


def instagram_client():
    token = required("INSTAGRAM_ACCESS_TOKEN")
    host = "graph.instagram.com"

    def api(path, **kwargs):
        return graph(host, token, f"{META_VERSION}/{path}", **kwargs)

    me = api("me", query={"fields": "id,user_id,username"})
    if me.get("username", "").lower() != required("INSTAGRAM_USERNAME").lstrip("@").lower():
        raise PublishError("Instagram connection does not match the intended account")
    return api, str(me.get("user_id") or me["id"])


def publish_instagram(account, post, result):
    api, user = account
    video = post["kind"] == "video"
    fields = {"caption": post["captions"]["instagram"]}
    if video:
        fields.update(media_type="REELS", video_url=post["media_url"], share_to_feed="true")
    else:
        fields["image_url"] = post["media_url"]
    container = api(f"{user}/media", form=fields)["id"]
    wait_for(
        lambda: api(container, query={"fields": "status_code"}),
        lambda r: r.get("status_code") == "FINISHED",
        lambda r: r.get("status_code") in {"ERROR", "EXPIRED"},
        "Instagram media processing",
    )
    post_id = api(f"{user}/media_publish", form={"creation_id": container})["id"]
    result["public_url"] = https_url(api(post_id, query={"fields": "permalink"})["permalink"])
    result["topic_link"] = "Use the profile link; this run did not post an Instagram comment"


def facebook_client():
    token = required("FACEBOOK_PAGE_TOKEN")

    def api(path, **kwargs):
        return graph("graph.facebook.com", token, f"{META_VERSION}/{path}", **kwargs)

    if api("me", query={"fields": "id"})["id"] != required("FACEBOOK_PAGE_ID"):
        raise PublishError("Facebook connection does not match the intended Page")
    return api, token


def publish_facebook(account, post, result):
    api, token = account
    caption = post["captions"]["facebook"]
    if post["kind"] == "video":
        started = api("me/video_reels", form={"upload_phase": "start"})
        video_id = started["video_id"]
        upload_url = https_url(started["upload_url"])
        if urllib.parse.urlsplit(upload_url).hostname != "rupload.facebook.com":
            raise PublishError("Unexpected Facebook upload URL")
        request(upload_url, body=b"", headers={"Authorization": f"OAuth {token}", "file_url": post["media_url"]})
        finished = api(
            "me/video_reels",
            form={
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": "PUBLISHED",
                "description": caption,
            },
        )
        if not finished.get("success"):
            raise PublishError("Facebook did not accept Reel publication")
        wait_for(
            lambda: api(video_id, query={"fields": "status"})["status"],
            lambda r: r.get("publishing_phase", {}).get("status") == "complete",
            lambda r: r.get("video_status") == "error"
            or any(r.get(phase, {}).get("status") == "error"
                   for phase in ("uploading_phase", "processing_phase", "publishing_phase")),
            "Facebook Reel publication",
        )
        post_id = finished.get("post_id") or video_id
        details = api(video_id, query={"fields": "permalink_url"})
    else:
        photo = api("me/photos", form={"url": post["media_url"], "caption": caption, "published": "true"})
        post_id = photo["post_id"]
        details = api(post_id, query={"fields": "permalink_url,is_published"})
        if details.get("is_published") is not True:
            raise PublishError("Facebook photo publication has not been verified")
    permalink = details["permalink_url"]
    result["public_url"] = https_url(urllib.parse.urljoin("https://www.facebook.com/", permalink))
    comment_id = api(f"{post_id}/comments", form={"message": post["detail_url"]})["id"]
    if post["detail_url"] not in api(comment_id, query={"fields": "message"}).get("message", ""):
        raise PublishError("Facebook topic link could not be verified in the comment")
    result["topic_comment_verified"] = True


def youtube_client():
    auth = request(
        "https://oauth2.googleapis.com/token",
        form={
            "client_id": required("YOUTUBE_CLIENT_ID"),
            "client_secret": required("YOUTUBE_CLIENT_SECRET"),
            "refresh_token": required("YOUTUBE_REFRESH_TOKEN"),
            "grant_type": "refresh_token",
        },
    )[0]
    headers = {"Authorization": f"Bearer {auth['access_token']}"}
    channels = request(
        "https://www.googleapis.com/youtube/v3/channels",
        query={"mine": "true", "part": "id"},
        headers=headers,
    )[0]
    if {item["id"] for item in channels.get("items", [])} != {CHANNEL_ID}:
        raise PublishError("YouTube connection does not match JD행정사")
    return headers


def publish_youtube(headers, post, result):
    try:
        with urllib.request.urlopen(post["media_url"], timeout=90) as response:
            https_url(response.geturl())
            if response.headers.get_content_type() != "video/mp4":
                raise PublishError("Video URL did not serve video/mp4")
            video = response.read(MAX_VIDEO_BYTES + 1)
    except OSError:
        raise PublishError("Could not download the prepared video") from None
    if not video or len(video) > MAX_VIDEO_BYTES:
        raise PublishError("Video must be smaller than 80 MiB for this workflow")
    _, response_headers = request(
        "https://www.googleapis.com/upload/youtube/v3/videos",
        query={"part": "snippet,status", "uploadType": "resumable"},
        payload={
            "snippet": {"title": post["youtube_title"], "description": post["captions"]["youtube"]},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": post["made_for_kids"]},
        },
        headers={**headers, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(video))},
    )
    session = https_url(response_headers["Location"])
    if urllib.parse.urlsplit(session).hostname not in {"www.googleapis.com", "youtube.googleapis.com"}:
        raise PublishError("Unexpected YouTube upload URL")
    uploaded = request(
        session, body=video, headers={**headers, "Content-Type": "video/mp4"}, method="PUT"
    )[0]
    video_id = uploaded["id"]

    def read_status():
        data = request(
            "https://www.googleapis.com/youtube/v3/videos",
            query={"id": video_id, "part": "status"},
            headers=headers,
        )[0]
        return data["items"][0]["status"] if data.get("items") else {}

    wait_for(
        read_status,
        lambda r: r.get("uploadStatus") == "processed" and r.get("privacyStatus") == "public",
        lambda r: r.get("uploadStatus") in {"failed", "rejected", "deleted"},
        "YouTube processing and public visibility",
    )
    result["public_url"] = f"https://www.youtube.com/shorts/{video_id}"
    result["topic_link"] = "Use the channel profile link; Shorts captions and comments are not clickable"


CLIENTS = {
    "threads": (threads_client, publish_threads),
    "instagram": (instagram_client, publish_instagram),
    "facebook": (facebook_client, publish_facebook),
    "youtube": (youtube_client, publish_youtube),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=CLIENTS)
    parser.add_argument("manifest", nargs="?")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    result = {"platform": args.platform, "status": "failed"}
    attempted = False
    try:
        if args.publish and not args.manifest:
            raise PublishError("A reviewed manifest is required for live publication")
        post = get_manifest(args.manifest, args.platform) if args.manifest else None
        connect, publish = CLIENTS[args.platform]
        account = connect()
        result["status"] = "connection_verified"
        if args.publish:
            attempted = True
            publish(account, post, result)
            result["status"] = "published"
    except (PublishError, KeyError, ValueError, TypeError, AttributeError, OSError) as exc:
        result["status"] = "published_followup_unverified" if result.get("public_url") else (
            "publication_unverified" if attempted else "failed"
        )
        result["error"] = str(exc) if isinstance(exc, PublishError) else "Invalid, missing, or unexpected input or API response"
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] in {"connection_verified", "published"} else 1


if __name__ == "__main__":
    sys.exit(main())
