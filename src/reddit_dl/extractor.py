import random
import re
import time

from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from curl_cffi.requests import Session
from curl_cffi.requests.exceptions import TooManyRedirects
from dataclasses import dataclass, field
from datetime import datetime, timezone
from queue import Queue
from threading import Lock
from typing import Iterator
from urllib.parse import urlsplit, urlunsplit

@dataclass
class Filter:
    user: str
    after: datetime | None = None
    before: datetime | None = None
    flairs: list[str] = field(default_factory=list)
    subreddits: list[str] = field(default_factory=list)

@dataclass(frozen=True)
class ExtractedMedia:
    url: str
    name: str
    created_at: datetime

class Extractor:
    HLS_URL_PATTERN = re.compile(r"^ *https://v\.redd\.it/[a-zA-Z0-9]+/HLSPlaylist\.m3u8(\?.*)? *$")
    PREVIEW_IMAGE_URL_PATTERN = re.compile(r"^ *https://preview\.redd\.it/[^/?#]+\.(?:png|jpe?g)(?:\?.*)? *$")
    IMAGE_URL_PATTERN = re.compile(r"^ *https://i\.redd\.it/[^/?#]+(?:\.(?:png|jpe?g))? *$")
    REDGIFS_VIDEO_PAGE_URL_PATTERN = re.compile(r"^ *https://(?:www\.)?redgifs\.com/watch/[^/?#]+ *$")
    REDGIFS_POSTER_URL_PATTERN = re.compile(r"^ *https://media\.redgifs\.com/[^/?#]+-poster\.jpg *$")
    REDGIFS_SILENT_VIDEO_URL_PATTERN = re.compile(r"^ *https://media\.redgifs\.com/[^/?#]+-silent\.mp4 *$")

    def __init__(self, session: Session, filter: Filter):
        self.session = session
        self.filter = filter
        self.lock = Lock()
        self.seen: set[str] = set()

    def emit(self, post: dict) -> Iterator[ExtractedMedia]:
        post_id = post["id"]

        with self.lock:
            if post_id in self.seen:
                return

            self.seen.add(post_id)

        if self.filter.flairs and post["link_flair_text"] not in self.filter.flairs:
            return

        if self.filter.subreddits and post["subreddit"] not in self.filter.subreddits:
            return

        created_at = datetime.fromtimestamp(post["created_utc"], timezone.utc)

        if self.filter.after and created_at <= self.filter.after:
            return

        if self.filter.before and created_at >= self.filter.before:
            return

        url = post["url"].strip()

        if self.IMAGE_URL_PATTERN.fullmatch(url):
            urls = [url]

        elif self.REDGIFS_VIDEO_PAGE_URL_PATTERN.fullmatch(url):
            secure_media = post.get("secure_media") or {}
            oembed = secure_media.get("oembed") or {}
            poster_url = oembed.get("thumbnail_url", "")

            if self.REDGIFS_POSTER_URL_PATTERN.fullmatch(poster_url):
                urls = [poster_url.strip().removesuffix("-poster.jpg") + ".mp4"]
            else:
                response = self.session.get(url)

                if 500 <= response.status_code <= 599:
                    raise RuntimeError("redgifs server is busy")

                if not 200 <= response.status_code <= 299:
                    return

                try:
                    soup = BeautifulSoup(response.text, "html.parser")
                except Exception:
                    return
                finally:
                    with suppress(Exception):
                        response.close()

                silent_video_url = soup.find("meta", property="og:video")["content"]

                if not self.REDGIFS_SILENT_VIDEO_URL_PATTERN.fullmatch(silent_video_url):
                    return

                urls = [silent_video_url.strip().removesuffix("-silent.mp4") + ".mp4"]

        elif gallery := post.get("media_metadata"):
            urls = []

            for gallery_item in gallery.values():
                if gallery_item["status"] == "unprocessed":
                    continue

                source = gallery_item.get("s") or {}

                if preview_image_url := source.get("u"):
                    if not self.PREVIEW_IMAGE_URL_PATTERN.fullmatch(preview_image_url):
                        continue

                    urls.append(preview_image_url.strip().replace("://preview.redd.it", "://i.redd.it"))

                elif gif_url := source.get("gif"):
                    urls.append(gif_url)

        else:
            reddit_video = (post.get("secure_media") or {}).get("reddit_video")

            if not reddit_video or reddit_video["transcoding_status"] == "error":
                return

            hls_playlist_url = reddit_video["hls_url"]

            if not self.HLS_URL_PATTERN.fullmatch(hls_playlist_url):
                return

            urls = [hls_playlist_url.strip()]

        for url in urls:
            try:
                clean_url = urlunsplit(urlsplit(url.strip())._replace(scheme="https", query="", fragment=""))
            except Exception:
                continue

            yield ExtractedMedia(
                name=post_id,
                url=clean_url,
                created_at=created_at,
            )

    def extract_from_reddit_api(self) -> Iterator[ExtractedMedia]:
        after = None

        while True:
            try:
                response = self.session.get(
                    f"https://www.reddit.com/user/{self.filter.user}/submitted/.json",
                    params={
                        "limit": 100,
                        "sort": "new",
                        "after": after,
                    },
                )
            except TooManyRedirects:
                break

            if response.status_code == 429:
                with suppress(Exception):
                    response.Close()

                time.sleep(float(response.headers["X-RateLimit-Reset"]))

                continue

            if 500 <= response.status_code <= 599:
                break

            if response.status_code != 200:
                raise RuntimeError(f"unexpected status code: {response.status_code}")

            payload = response.json()

            with suppress(Exception):
                response.Close()

            for child in payload["data"]["children"]:
                yield from self.emit(child["data"])

            after = payload["data"]["after"]

            if after is None:
                break

            time.sleep(random.randint(1, 10))

    def extract_from_arctic_shift_api(self) -> Iterator[ExtractedMedia]:
        before = time.time()

        while True:
            try:
                response = self.session.get(
                    "https://arctic-shift.photon-reddit.com/api/posts/search",
                    params={
                        "author": self.filter.user,
                        "limit": "auto",
                        "sort": "desc",
                        "before": before,
                    },
                )
            except TooManyRedirects:
                break

            if response.status_code == 422:
                with suppress(Exception):
                    response.Close()

                time.sleep(float(response.headers["X-RateLimit-Reset"]) / 1000)

                continue

            if 500 <= response.status_code <= 599:
                break

            if response.status_code != 200:
                raise RuntimeError(f"unexpected status code: {response.status_code}")

            payload = response.json()

            with suppress(Exception):
                response.Close()

            for post in payload["data"] :
                yield from self.emit(post)

            if len(posts) < 100:
                break

            before = payload["data"][-1]["created_utc"]

    def extract(self) -> Iterator[ExtractedMedia]:
        results = Queue()
        sentinel = object()

        def worker(extractor):
            try:
                for media in extractor():
                    results.put(media)
            except Exception as exception:
                results.put(exception)
            finally:
                results.put(sentinel)

        with ThreadPoolExecutor(max_workers=2) as executor:
            for extractor in (
                self.extract_from_reddit_api,
                self.extract_from_arctic_shift_api,
            ):
                executor.submit(worker, extractor)

            completed = 0

            while completed < 2:
                item = results.get()

                if item is sentinel:
                    completed += 1
                elif isinstance(item, Exception):
                    raise item
                else:
                    yield item

