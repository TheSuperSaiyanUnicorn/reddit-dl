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
from enum import Enum, auto
from queue import Queue
from threading import Lock
from typing import Iterator
from urllib.parse import urlsplit, urlunsplit

@dataclass(frozen=True)
class Media:
    url: str
    name: str
    created_at: datetime

class MapStatus(Enum):
    SKIP = auto()
    STOP = auto()
    SUCCESS = auto()

@dataclass
class MapResult:
    status: MapStatus
    medias: list[Media] = field(default_factory=list)

@dataclass
class Filter:
    user: str
    after: datetime | None = None
    before: datetime | None = None
    flairs: list[str] = field(default_factory=list)
    subreddits: list[str] = field(default_factory=list)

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
		
		self.filter.after=(self.filter.after.replace(tzinfo=local_timezone).astimezone(timezone.utc) if self.filter.after else None)
		self.filter.before=(self.filter.before.replace(tzinfo=local_timezone).astimezone(timezone.utc) if self.filter.before else None)

    def map_post_to_media(self, post: dict) -> MapResult:
        created_at = datetime.fromtimestamp(post["created_utc"], timezone.utc)

        if self.filter.after and created_at <= self.filter.after:
            return MapResult(status=MapStatus.STOP)
        elif self.filter.before and created_at >= self.filter.before:
            return MapResult(status=MapStatus.SKIP)
        elif self.filter.flairs and post["link_flair_text"] not in self.filter.flairs:
            return MapResult(status=MapStatus.SKIP)
        elif self.filter.subreddits and post["subreddit"] not in self.filter.subreddits:
            return MapResult(status=MapStatus.SKIP)

        url = post["url"].lstrip()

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
                    raise RuntimeError("redgifs server is busy. try again later")
                elif not 200 <= response.status_code <= 299:
                    return MapResult(status=MapStatus.SKIP)

                try:
                    soup = BeautifulSoup(response.text, "html.parser")
                except Exception:
                    return MapResult(status=MapStatus.SKIP)
                finally:
                    with suppress(Exception):
                        response.close()

                silent_video_url = soup.find("meta", property="og:video")["content"]

                if not self.REDGIFS_SILENT_VIDEO_URL_PATTERN.fullmatch(silent_video_url):
                    return MapResult(status=MapStatus.SKIP)

                urls = [silent_video_url.lstrip().removesuffix("-silent.mp4") + ".mp4"]
        elif gallery := post.get("media_metadata"):
            urls = []

            for item in gallery.values():
                if item["status"] == "unprocessed":
                    continue

                source = item.get("s") or {}

                if preview_url := source.get("u"):
                    if self.PREVIEW_IMAGE_URL_PATTERN.fullmatch(preview_url):
                        urls.append(preview_url.lstrip().replace("preview.redd.it", "i.redd.it", 1))
                elif gif_url := source.get("gif"):
                    urls.append(gif_url.lstrip())
        else:
            reddit_video = (post.get("secure_media") or {}).get("reddit_video")

            if not reddit_video or reddit_video["transcoding_status"] == "error":
                return MapResult(status=MapStatus.SKIP)

            hls_url = reddit_video["hls_url"]

            if not self.HLS_URL_PATTERN.fullmatch(hls_url):
                return MapResult(status=MapStatus.SKIP)

            urls = [hls_url.lstrip()]

        medias = []

        for url in urls:
            clean_url = urlunsplit(urlsplit(url.strip())._replace(scheme="https", query="", fragment=""))

            with self.lock:
                if clean_url in self.seen:
                    continue

                self.seen.add(clean_url)

            medias.append(Media(name=post["id"], url=clean_url, created_at=created_at))

        return MapResult(medias=medias, status=MapStatus.SUCCESS)

    def extract_from_reddit_api(self) -> Iterator[Media]:
        after = None

        while True:
            response = self.session.get(
                f"https://www.reddit.com/user/{self.filter.user}/submitted/.json",
                params={
                    "limit": 100,
                    "sort": "new",
                    **({"after": after} if after is not None else {}),
                },
            )

            if response.status_code == 429:
                with suppress(Exception):
                    response.Close()

                time.sleep(float(response.headers["X-RateLimit-Reset"]))

                continue
            elif response.status_code in (401, 403):
                raise RuntimeError(
                    "Unauthorized. Check if your Reddit account is logged in through "
                    "the specified browser profile and its cookies are still valid. "
                    "If everything is correct, Reddit may have temporarily blocked your IP "
                    "due to too many requests from this tool. In that case, please open an "
                    "issue on the project repository so contributors can investigate and fix the problem."
                )
            elif 300 <= response.status_code <= 499:
                with suppress(Exception):
                    response.Close()

                continue
            elif 500 <= response.status_code <= 599:
                raise RuntimeError("reddit server is busy. try again later")
            elif response.status_code != 200:
                raise RuntimeError(f"unexpected status code: {response.status_code}")

            payload = response.json()

            with suppress(Exception):
                response.Close()

            for child in payload["data"]["children"]:
                result = self.map_post_to_media(child["data"])

                match result.status:
                    case MapStatus.STOP:
                        return
                    case MapStatus.SKIP:
                        continue
                    case MapStatus.SUCCESS:
                        yield from result.medias

            after = payload["data"]["after"]

            if after is None:
                break

            time.sleep(random.randint(1, 10))

    def extract_from_arctic_shift_api(self) -> Iterator[Media]:
        before = None

        while True:
            response = self.session.get(
                "https://arctic-shift.photon-reddit.com/api/posts/search",
                params={
                    "author": self.filter.user,
                    "limit": "auto",
                    "sort": "desc",
                    **({"before": before} if before is not None else {}),
                },
            )

            if response.status_code == 422:
                with suppress(Exception):
                    response.Close()

                time.sleep(float(response.headers["X-RateLimit-Reset"]) / 1000)

                continue
            elif 500 <= response.status_code <= 599:
                break
                raise RuntimeError("artict shift server is busy. try again later")
            elif response.status_code != 200:
                raise RuntimeError(f"unexpected status code: {response.status_code}")

            payload = response.json()

            with suppress(Exception):
                response.Close()

            for post in payload["data"] :
                result = self.map_post_to_media(post)

                match result.status:
                    case MapStatus.STOP:
                        return
                    case MapStatus.SKIP:
                        continue
                    case MapStatus.SUCCESS:
                        yield from result.medias

            if len(payload["data"]) < 100:
                break

            before = str(payload["data"][-1]["created_utc"])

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
