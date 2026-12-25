from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from ..context import troubles

router = APIRouter(tags=["System"])


class Report(BaseModel):
    kind: Literal["page", "script", "player"] = Field(
        description="page: a screen that broke. script: an error the page went on after. player: a video no way played.")
    message: str = Field(max_length=1000)
    where: str = Field("", max_length=300, description="The page's path, as /watch/yt:…")
    video: str = Field("", max_length=80)
    title: str = Field("", max_length=300)


@router.post("/reports", status_code=204, summary="The page says what broke in it (told on Discord, once a day each)")
async def report(body: Report):
    if troubles.reported():
        if body.kind == "player":
            troubles.unplayed(body.video, body.title or body.video, body.message)
        else:
            crashed = body.kind == "page"
            troubles.tell(f"{body.kind}:{body.message[:120]}", "A page crashed" if crashed else "The page had an error",
                          {"Page": body.where, "Error": body.message}, sure=1 if crashed else 3)
    return Response(status_code=204)
