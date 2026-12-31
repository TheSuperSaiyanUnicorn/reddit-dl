import platform
import typer

from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from reddit_dl.extractor import Extractor, Filter
from reddit_dl.request import Browser, new_session

os = platform.system()

match os:
    case "Linux":
        supported_browsers = Literal["firefox", "chromium", "chrome", "brave", "vivaldi"]
    case "Windows":
        supported_browsers = Literal["firefox", "librewolf", "chromium", "chrome", "brave", "vivaldi"]
    case _:
        raise RuntimeError(f"unsupported OS: {os}")

app = typer.Typer(add_completion=False)

@app.command()
def main(
    username: Annotated[
        str,
        typer.Option(
            help="Reddit username to download posts from"
        )
    ],
    browser: Annotated[
        supported_browsers,
        typer.Option(
            envvar="BROWSER_NAME",
            help="Browser name used to retrieve authentication cookies"
        )
    ],
    profile: Annotated[
        Path | None,
        typer.Option(
            envvar="BROWSER_PROFILE",
            metavar="path",
            help="Path to the browser profile logged into Reddit"
        )
    ] = None,
    subreddits: Annotated[
        list[str] | None,
        typer.Option(
            metavar="name",
            help="Only download posts from these subreddits"
        )
    ] = None,
    flairs: Annotated[
        list[str] | None,
        typer.Option(
            metavar="name,...",
            help="Only download posts with these flairs"
        )
    ] = None,
    after: Annotated[
        datetime | None,
        typer.Option(
            formats=["%d/%m/%Y %H:%M:%S"],
            metavar="DD/MM/YY HH:MM:SS",
            help="Only download posts created after this date"
        )
    ] = None,
    before: Annotated[
        datetime | None,
        typer.Option(
            formats=["%d/%m/%Y %H:%M:%S"],
            metavar="DD/MM/YY HH:MM:SS",
            help="Only download posts created before this date"
        )
    ] = None,
):
    session = new_session(Browser(name=browser, profile=profile))

    local_timezone = datetime.now().astimezone().tzinfo

    after=(
        after.replace(tzinfo=local_timezone).astimezone(timezone.utc)
        if after else None
    )
    before=(
        before.replace(tzinfo=local_timezone).astimezone(timezone.utc)
        if before else None
    )

    extractor = Extractor(
        session,
        Filter(
            user=username,
            after=after,
            before=before,
            flairs=flairs,
            subreddits=subreddits,
        )
    )

    for media in extractor.extract():
        print(media)

if __name__ == "__main__":
    app()
