import logging

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from ...domain import Post
from ...links import videos_in

from ...feeds import FeedIn, FeedPatch
from .. import schemas
from ..auth import need
from ..deps import Ctx

router = APIRouter(tags=["Feeds"])
log = logging.getLogger("subfeed")
_PROBLEMS = {403: {"model": schemas.Problem}, 404: {"model": schemas.Problem}, 409: {"model": schemas.Problem},
             422: {"model": schemas.Problem}}


@router.get("/sources", summary="Where posts can come from", response_model=schemas.SourceList)
def list_sources(ctx: Ctx):
    return {"sources": [source.describe() for source in ctx.sources.values()]}


@router.get("/feeds", summary="Every feed, oldest first", response_model=schemas.FeedList)
def list_feeds(ctx: Ctx):
    counts = ctx.posts.counts()
    return {"feeds": [ctx.feeds.public(row, counts) for row in ctx.feeds.rows()]}


@router.post("/feeds", status_code=201, summary="Make a feed", response_model=schemas.Feed, responses=_PROBLEMS)
def create_feed(body: FeedIn, ctx: Ctx, who=need("feeds")):
    """It is read at once: a new feed first takes the community's history
    (Settings, backfill_posts), then its newest posts."""
    feed = ctx.feeds.public(ctx.feeds.create(body, ctx.settings().default_poll_minutes))
    log.info("%s made feed %s (%s %s)", who.name, feed["slug"], feed["source"], feed["target"])
    return feed


@router.get("/feeds/{slug}", summary="One feed", response_model=schemas.Feed, responses=_PROBLEMS)
def get_feed(slug: str, ctx: Ctx):
    return ctx.feeds.public(ctx.feeds.row(slug), ctx.posts.counts())


@router.patch("/feeds/{slug}", summary="Change a feed; what is left out keeps its value",
              response_model=schemas.Feed, responses=_PROBLEMS)
def update_feed(slug: str, body: FeedPatch, ctx: Ctx, who=need("feeds")):
    """Another target is another community: the posts found so far go, and
    its history is read again."""
    feed = ctx.feeds.public(ctx.feeds.update(slug, body), ctx.posts.counts())
    log.info("%s changed feed %s: %s", who.name, slug, body.model_dump(exclude_unset=True))
    return feed


@router.delete("/feeds/{slug}", status_code=204, summary="Remove a feed and its posts", responses=_PROBLEMS)
def delete_feed(slug: str, ctx: Ctx, who=need("feeds")):
    ctx.feeds.delete(slug)
    log.info("%s removed feed %s", who.name, slug)
    return Response(status_code=204)


class SeenPost(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9]{1,16}$", description="The post's id (abc12, without t3_).")
    title: str = Field(max_length=400)
    url: str = Field(pattern=r"^https://(www\.|old\.)?reddit\.com/\S{1,400}$", description="The post itself.")
    author: str | None = Field(None, max_length=40)
    posted_at: float = Field(gt=1_100_000_000, description="When it was posted (seconds since 1970).")
    link: str | None = Field(None, max_length=2000, description="What it links to; none for a text post.")


class SeenPosts(BaseModel):
    posts: list[SeenPost] = Field(max_length=250)
    via: str = Field("a browser", max_length=60, description="What saw them, for the feed's last read.")


@router.post("/feeds/{slug}/posts", summary="Add posts a browser saw on the community's page",
             response_model=schemas.Seen, responses=_PROBLEMS)
def add_seen_posts(slug: str, body: SeenPosts, ctx: Ctx, _who=need("feeds")):
    """For a community its source won't read (Reddit shows it only to people signed in): the userscript
    (/subfeed.user.js) sends what the page shows. Kept like a read's posts; the feed counts as working."""
    row = ctx.feeds.row(slug)
    posts = [Post(id=p.id, title=p.title.strip(), url=p.url, author=p.author or None, posted_at=p.posted_at,
                  videos=videos_in(p.link), link=None if not p.link or "/comments/" in p.link else p.link)
             for p in body.posts]
    return {"added": ctx.poller.deliver(row, posts, body.via), "seen": len(posts)}


@router.post("/feeds/{slug}/refresh", summary="Read it now", response_model=schemas.Feed, responses=_PROBLEMS)
def refresh_feed(slug: str, ctx: Ctx, _who=need("feeds")):
    """Returns at once; the read follows within seconds (its last says how it went)."""
    return ctx.feeds.public(ctx.feeds.refresh(slug), ctx.posts.counts())
