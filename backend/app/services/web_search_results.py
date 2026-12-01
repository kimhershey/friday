"""
@file web_search_results.py
@description service 계층(SVC-BLT-09) — 검색 엔진의 결과 페이지에서 읽은 링크 가운데 검색 결과를 골라냅니다.
@module backend.app.services.web_search_results

검색 엔진마다 화면의 구조가 달라, 특정 엔진의 구조에 기대지 않고 링크의 성질로 고릅니다.
검색 엔진 밖으로 나가는 링크이고 글이 있으면 결과로 봅니다.
"""

from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from backend.app.ports.web_browser import PageLink

# 검색 엔진이 결과 주소를 감싸 넘겨 보낼 때 실제 주소를 담는 질의 이름.
_REDIRECT_KEYS = ("uddg", "url", "q", "u")
# 나라 최상위 이름 아래에 쓰는 갈래(예: co.kr, or.kr).
_COUNTRY_BRANCHES = frozenset({"co", "or", "go", "ac", "ne", "re", "pe", "com", "net", "org"})
# 결과의 제목으로 볼 링크 글의 최소 글자 수.
_MIN_TITLE_CHARACTERS = 2
# 결과 하나의 요약으로 돌려주는 최대 글자 수.
MAX_SNIPPET_CHARACTERS = 300


@dataclass(frozen=True)
class SearchHit:
    """
    검색 결과 하나.

    @param title: 결과의 제목
    @param url: 결과의 주소
    @param snippet: 결과의 요약. 없으면 빈 글
    """

    title: str
    url: str
    snippet: str = ""


def _site_of(host: str) -> str:
    """
    호스트 이름에서 사이트의 이름을 내줍니다. 같은 사이트의 다른 호스트를 알아보는 데 씁니다.

    끝 두 마디를 쓰고, "co.kr"처럼 나라 아래의 갈래로 끝나면 세 마디를 씁니다.
    """
    labels = host.lower().split(".")
    has_country_branch = (
        len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _COUNTRY_BRANCHES
    )
    size = 3 if has_country_branch else 2
    return ".".join(labels[-size:])


def _unwrap(url: str, engine_site: str) -> str:
    """검색 엔진이 넘겨 보내기 주소로 감싼 링크면 실제 주소를 꺼냅니다."""
    parts = urlsplit(url)
    if _site_of(parts.hostname or "") != engine_site:
        return url
    query = parse_qs(parts.query)
    for key in _REDIRECT_KEYS:
        for candidate in query.get(key, ()):
            if candidate.startswith(("http://", "https://")):
                return candidate
    return url


def _snippet(link: PageLink, title: str) -> str:
    """링크를 둘러싼 글에서 제목을 뺀 나머지를 요약으로 씁니다."""
    words = " ".join(link.context.replace(title, " ", 1).split())
    if len(words) > MAX_SNIPPET_CHARACTERS:
        return f"{words[:MAX_SNIPPET_CHARACTERS]}…"
    return words


def extract_results(
    links: tuple[PageLink, ...], *, engine_url: str, limit: int
) -> tuple[SearchHit, ...]:
    """
    결과 페이지의 링크에서 검색 결과를 골라냅니다.

    @param links: 결과 페이지에서 읽은 링크(화면에 나온 순서)
    @param engine_url: 검색 엔진의 주소. 엔진 자신으로 가는 링크를 거르는 데 씁니다.
    @param limit: 돌려줄 결과의 최대 수
    @returns: 검색 결과. 같은 주소는 한 번만 넣습니다.
    """
    engine_site = _site_of(urlsplit(engine_url).hostname or "")
    hits: list[SearchHit] = []
    seen: set[str] = set()
    for link in links:
        title = " ".join(link.text.split())
        if len(title) < _MIN_TITLE_CHARACTERS:
            continue
        url = _unwrap(link.url, engine_site)
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            continue
        # 검색 엔진 자신의 메뉴와 설정 링크는 결과가 아닙니다.
        if _site_of(parts.hostname or "") == engine_site:
            continue
        key = url.split("#", 1)[0]
        if key in seen:
            continue
        seen.add(key)
        hits.append(SearchHit(title=title, url=url, snippet=_snippet(link, title)))
        if len(hits) >= limit:
            break
    return tuple(hits)
