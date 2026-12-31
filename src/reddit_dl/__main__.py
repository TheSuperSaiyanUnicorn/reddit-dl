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
    case _:
        raise RuntimeError(f"unsupported operating system: {os}")

app = typer.Typer(add_completion=False)

@app.command()
def main(
    username: str,
    browser: Annotated[supported_browsers, typer.Option(envvar="REDDITDL_BROWSER")],
    profile: Annotated[Path | None, typer.Option(envvar="REDDITDL_PROFILE", metavar="path")] = None,
    subreddits: Annotated[list[str] | None, typer.Option(metavar="name,...")] = None,
    flairs: Annotated[list[str] | None, typer.Option(metavar="name,...")] = None,
    after: Annotated[datetime | None, typer.Option(formats=["%d/%m/%Y %H:%M:%S"], metavar="DD/MM/YY HH:MM:SS")] = None,
    before: Annotated[datetime | None, typer.Option(formats=["%d/%m/%Y %H:%M:%S"], metavar="DD/MM/YY HH:MM:SS")] = None,
):
    session = new_session(Browser(name=browser, profile=profile))

    local_timezone = datetime.now().astimezone().tzinfo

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
