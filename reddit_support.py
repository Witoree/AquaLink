"""Find the video of a public Reddit post without an account or a browser.

Reddit now refuses anonymous access to the JSON API used by yt-dlp. Its official
embed page, meant for showing public posts on other websites, still lists the
video address. Posts that Reddit does not expose there keep requiring a session.
"""
from html.parser import HTMLParser
import json
import re
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlsplit

MAX_PAGE_BYTES = 8 * 1024 * 1024
TIMEOUT = 20
_POST_PATH = re.compile(r"/(?:(?:r|user|u)/[^/]+/)?comments/([0-9a-z]+)(?:/|$)", re.IGNORECASE)
_SHARE_PATH = re.compile(r"/(?:r|user|u)/[^/]+/s/[0-9A-Za-z]+/?$")
_VIDEO_ID = re.compile(r"/([0-9a-z]{6,20})(?:/|$)", re.IGNORECASE)


def _host(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _is_reddit(host):
    return host in {"reddit.com", "redd.it"} or host.endswith(".reddit.com")


def is_reddit_url(url):
    return _is_reddit(_host(url)) or _host(url) == "v.redd.it"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


def _open(url, user_agent, follow=True):
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "text/html"})
    opener = urllib.request.build_opener(*(() if follow else (_NoRedirect(),)))
    return opener.open(request, timeout=TIMEOUT)


def _redirect_target(url, user_agent):
    try:
        with _open(url, user_agent, follow=False):
            return None
    except urllib.error.HTTPError as error:
        location = error.headers.get("Location") if 300 <= error.code < 400 else None
        error.close()
        target = urljoin(url, location) if location else ""
        return target if urlsplit(target).scheme == "https" and _is_reddit(_host(target)) else None


def post_id(url, user_agent):
    """Accept full, short (redd.it) and app share (/s/) links."""
    for _ in range(4):
        path = urlsplit(url).path
        match = _POST_PATH.search(path)
        if match:
            return match.group(1).lower()
        if _host(url) == "redd.it":
            match = re.fullmatch(r"/([0-9a-z]+)/?", path, re.IGNORECASE)
            return match.group(1).lower() if match else None
        if not _SHARE_PATH.search(path):
            return None
        url = _redirect_target(url, user_agent)
        if not url:
            return None
    return None


class _EmbedPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.player = None
        self.post = {}
        self.title = ""
        self._in_link = self._in_title = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "shreddit-player" and self.player is None:
            self.player = attrs.get("src") or None
        elif tag == "faceplate-tracker" and not self.post:
            try:
                post = json.loads(attrs.get("data-faceplate-tracking-context") or "{}").get("post")
            except (ValueError, AttributeError):
                post = None
            if isinstance(post, dict):
                self.post = post
        elif tag == "a" and attrs.get("id") == "embed-title":
            self._in_link = True
        elif tag == "h1" and self._in_link and not self.title:
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "h1":
            self._in_title = False
        elif tag == "a":
            self._in_link = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _video_id(url):
    if _host(url) != "v.redd.it":
        return None
    match = _VIDEO_ID.match(urlsplit(url).path)
    return match.group(1) if match else None


def _engine_arguments(title, identifier, page):
    """Name the file after the post; the playlist itself has no title."""
    arguments = []
    for field, value in (("title", title), ("id", identifier), ("webpage_url", page)):
        arguments.extend(("--replace-in-metadata", field, r"(?s)^.+$", value.replace("\\", r"\\")))
    return arguments


def allow_silent(format_selector):
    """Many Reddit videos have no audio track; accept the picture alone as a last resort."""
    height = re.search(r"\[height<=\d+\]", format_selector)
    return f"{format_selector}/bv*{height.group(0) if height else ''}"


def parse_embed(page, identifier):
    """Return (media URL, engine arguments), or None when no video is exposed."""
    parser = _EmbedPage()
    parser.feed(page)
    if parser.post.get("id") not in (None, f"t3_{identifier}"):
        return None
    video = _video_id(parser.player or "")
    if video:
        title = " ".join(parser.title.split()) or "Vídeo do Reddit"
        return (f"https://v.redd.it/{video}/DASHPlaylist.mpd",
                _engine_arguments(title, identifier, f"https://www.reddit.com/comments/{identifier}"))
    # GIF posts are served as a silent MP4 from Reddit's own preview host.
    if _host(parser.player or "") in {"preview.redd.it", "external-preview.redd.it"}:
        # That host answers with a web page instead of the file when HTML is accepted.
        return parser.player, ["--add-headers", "Accept:video/mp4,*/*;q=0.5",
                               *_engine_arguments(" ".join(parser.title.split()) or "GIF do Reddit", identifier,
                                                  f"https://www.reddit.com/comments/{identifier}")]
    # A post may only point to a video hosted elsewhere, such as YouTube.
    link = parser.post.get("url")
    if isinstance(link, str) and urlsplit(link).scheme == "https" and not is_reddit_url(link) \
            and not _host(link).endswith(".redd.it") and parser.post.get("type") not in {"image", "gallery", "gif"}:
        return link, []
    return None


def find_public_video(url, user_agent):
    """Resolve a Reddit link. None means: let the regular engine handle it."""
    try:
        video = _video_id(url)
        if video:
            return (f"https://v.redd.it/{video}/DASHPlaylist.mpd",
                    _engine_arguments("Vídeo do Reddit", video, f"https://v.redd.it/{video}"))
        identifier = post_id(url, user_agent)
        if not identifier:
            return None
        # Reddit resolves the post by its ID; the community name is not checked.
        with _open(f"https://embed.reddit.com/r/reddit/comments/{identifier}/", user_agent) as response:
            if _host(response.geturl()) != "embed.reddit.com":
                return None
            page = response.read(MAX_PAGE_BYTES).decode("utf-8", errors="replace")
        return parse_embed(page, identifier)
    except (OSError, ValueError):
        return None
