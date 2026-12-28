import typer
from datetime import datetime
from pathlib import Path
from typing import Annotated

from reddit_dl.extractor import Extractor, Filter
from reddit_dl.request import Browser, new_session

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
        str,
        typer.Option(
            envvar="BROWSER_NAME",
            metavar="name",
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
            formats=["%d/%m/%y %I:%M:%S %p"],
            metavar="DD/MM/YY HH:MM:SS AM/PM",
            help="Only download posts created after this date"
        )
    ] = None,
    before: Annotated[
        datetime | None,
        typer.Option(
            formats=["%d/%m/%y %I:%M:%S %p"],
            metavar="DD/MM/YY HH:MM:SS AM/PM",
            help="Only download posts created before this date"
        )
    ] = None,
):
    print(supported_browsers())
    return

    session = new_session(Browser(name=browser, profile=profile))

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
