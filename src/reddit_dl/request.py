import platform
import re
import rookie_cookies

from contextlib import suppress
from curl_cffi import requests
from dataclasses import dataclass
from http.cookiejar import CookieJar
from pathlib import Path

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

def browser_cookies2(browser: Browser) -> CookieJar:
    try:
        all_cookies = rookie_cookies.jar(
            include_session=True,
            browser=browser.name,
            profile=str(browser.profile) if browser.profile else None
        )
    except rookie_cookies.RookieRequestError as error:
        if 'unknown browser id' in str(error):
            print(f'Unknown browser: {browser.name}')
            print()
            print('Available browsers:')
            for browser in rookie_cookies.supported_browsers():
                print(f'\t{browser['id']}')
            raise SystemExit(1)
        else:
            raise

    reddit_cookies = CookieJar()

    for cookie in all_cookies:
        match cookie.domain:
            case 'reddit.com' | '.reddit.com' | 'www.reddit.com':
                reddit_cookies.set_cookie(cookie)

    return reddit_cookies

def new_session(browser: Browser) -> requests.Session:
    return requests.Session(
        impersonate="firefox",
        timeout=60,
        cookies=browser_cookies(browser),
    )
