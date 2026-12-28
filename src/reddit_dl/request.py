import rookie_cookies

from dataclasses import dataclass
from curl_cffi import requests
from http.cookiejar import CookieJar

@dataclass
class Browser:
    name: str
    profile: Path | None = None

def browser_cookies(browser: Browser) -> CookieJar:
    all_cookies = rookie_cookies.jar(
        include_session=True,
        browser=browser.name,
        profile=str(browser.profile) if browser.profile else None,
    )

    reddit_cookies = CookieJar()

    for cookie in all_cookies:
        if cookie.domain == "reddit.com" or cookie.domain.endswith(".reddit.com"):
            reddit_cookies.set_cookie(cookie)

    return reddit_cookies

def new_session(browser: Browser) -> requests.Session:
    return requests.Session(
        impersonate="firefox",
        timeout=60,
        cookies=browser_cookies(browser),
    )

