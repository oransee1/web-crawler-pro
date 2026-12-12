"""카테고리 목록 → 서브페이지(상세 페이지) 2단계 심층 크롤링 유틸리티 모듈."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from core.analyzer import detect_repeating_containers

_LINK_ATTRS: tuple[str, ...] = (
    "href",
    "appprddtlurl",
    "data-href",
    "data-url",
    "data-link",
)

_IGNORE_URL_PATTERNS: tuple[str, ...] = (
    "/login",
    "/join",
    "/signup",
    "/cart",
    "/wishlist",
    "/likes/",
    "/mypage",
    "/cscenter",
    "/notice",
    "/faq",
    "javascript:",
)

_DETAIL_PATH_HINTS: tuple[str, ...] = (
    "/product",
    "/products",
    "/goods",
    "/item",
    "/items",
    "/detail",
    "/view",
    "/article",
    "/post",
    "prdno=",
    "productno=",
    "goodsno=",
)


def parse_category_entries(raw_text: str) -> list[dict[str, str]]:
    """여러 줄 텍스트에서 `카테고리명 | URL` 또는 `URL` 목록을 파싱합니다."""
    entries: list[dict[str, str]] = []
    for raw_line in (raw_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        category = ""
        url = ""
        if "|" in line:
            left, right = line.split("|", 1)
            category = left.strip()
            url = right.strip()
        else:
            url = line

        if not url:
            continue
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        entries.append({"category": category, "url": url})
    return entries


_CATEGORY_CODE_PREFIX_MAP: dict[str, str] = {
    "111": "골프",
}

_MID_TO_MAJOR_HINTS: tuple[tuple[str, str], ...] = (
    ("여성의류", "여성"),
    ("여성", "여성"),
    ("남성의류", "남성"),
    ("남성", "남성"),
    ("골프", "골프"),
    ("스포츠", "스포츠"),
    ("아웃도어", "스포츠"),
    ("슈즈", "슈즈/ACC"),
    ("가방", "슈즈/ACC"),
    ("잡화", "슈즈/ACC"),
    ("뷰티", "뷰티"),
    ("식품", "식품/라이프"),
)


def _infer_major_from_url(url: str) -> str:
    """URL 경로 내 카테고리 코드(예: /categories/111001010 → 111=골프)로 대분류를 추론합니다."""
    match = re.search(r"/categories/(\d+)", url or "")
    if not match:
        return ""
    code = match.group(1)
    for prefix, major in _CATEGORY_CODE_PREFIX_MAP.items():
        if code.startswith(prefix):
            return major
    return ""


def _infer_major_from_mid(mid: str, sub: str = "") -> str:
    """중분류/소분류 명칭의 키워드 힌트로 대분류를 추론합니다."""
    combined = f"{mid} {sub}".strip()
    for hint, major in _MID_TO_MAJOR_HINTS:
        if hint in combined:
            return major
    return ""


def _extract_dom_category_parts(raw_html: str) -> list[str]:
    """HTML의 브레드크럼과 활성 탭에서 정제된 카테고리 경로 토큰 목록을 추출합니다."""
    if not raw_html:
        return []
    soup = BeautifulSoup(raw_html, "lxml")
    ignore_tokens = {
        "홈",
        "home",
        "전체",
        "all",
        ">",
        "/",
        "·",
        "로그인",
        "login",
        "로그아웃",
        "logout",
        "회원가입",
        "join",
        "마이페이지",
        "장바구니",
        "고객센터",
    }

    def _clean_parts(raw_list: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in raw_list:
            txt = re.sub(r"\s+", " ", raw).strip()
            if not txt or len(txt) > 30 or txt.lower() in ignore_tokens:
                continue
            if txt not in cleaned:
                cleaned.append(txt)
        return cleaned

    for selector in (
        "[class*='breadcrumb'] li",
        "[class*='breadcrumb'] a",
        "[class*='location'] li",
        "[class*='location'] a",
    ):
        parts = _clean_parts([el.get_text(" ", strip=True) for el in soup.select(selector)])
        if len(parts) >= 2:
            return parts

    active_parts = _clean_parts(
        [
            el.get_text(" ", strip=True)
            for el in soup.select(".on, .active, .selected, [aria-current='page'], [aria-selected='true']")
        ]
    )
    if active_parts:
        return active_parts[:4]

    if soup.title and soup.title.string:
        title = re.sub(r"\s+", " ", soup.title.string).strip()
        for sep in (" | ", " - ", " : "):
            if sep in title:
                title = title.split(sep, 1)[0].strip()
        if title:
            return [title]
    return []


def resolve_category_hierarchy(
    explicit_label: str = "",
    raw_html: str = "",
    url: str = "",
) -> tuple[str, str, str]:
    """입력 라벨, 페이지 DOM(브레드크럼/활성 탭), URL 코드 매핑을 종합해 (대분류, 중분류, 소분류)를 반환합니다."""
    explicit_parts = [
        p.strip()
        for p in re.split(r"\s*[>\-]\s*", explicit_label or "")
        if p.strip()
    ]
    dom_parts = _extract_dom_category_parts(raw_html)

    major = ""
    mid = ""
    sub = ""

    # 1순위: 사용자가 명시한 계층(대분류 > 중분류 > 소분류)
    if len(explicit_parts) >= 3:
        major, mid, sub = explicit_parts[0], explicit_parts[1], explicit_parts[-1]
    elif len(explicit_parts) == 2:
        mid, sub = explicit_parts[0], explicit_parts[1]
    elif len(explicit_parts) == 1:
        sub = explicit_parts[0]

    # 2순위: 페이지 내 브레드크럼 / 활성 탭으로 비어 있는 계층 보완
    if not (major and mid and sub):
        if len(dom_parts) >= 3:
            major = major or dom_parts[0]
            mid = mid or dom_parts[1]
            sub = sub or dom_parts[-1]
        elif len(dom_parts) == 2:
            mid = mid or dom_parts[0]
            sub = sub or dom_parts[1]
        elif len(dom_parts) == 1:
            sub = sub or dom_parts[0]

    # 3순위: URL 코드 매핑 및 중분류 키워드 힌트 → 최후 폴백 "미분류"
    if not major:
        major = _infer_major_from_url(url) or _infer_major_from_mid(mid, sub) or "미분류"

    return major, mid, sub


def infer_category_title(raw_html: str, url: str) -> str:
    """HTML의 활성 카테고리 탭/브레드크럼/제목 등에서 전체 카테고리 경로를 추론합니다."""
    major, mid, sub = resolve_category_hierarchy("", raw_html, url)
    parts = [p for p in (major, mid, sub) if p and p != "미분류"]
    if parts:
        return " > ".join(parts)
    parsed = urlparse(url)
    return parsed.path.strip("/") or parsed.netloc or "미분류"


def _read_link_from_tag(tag: Tag, base_url: str) -> str:
    for attr in _LINK_ATTRS:
        raw = tag.get(attr)
        if not raw:
            continue
        if isinstance(raw, list):
            raw = raw[0] if raw else ""
        val = str(raw).strip()
        if not val or val.startswith("#") or val.lower().startswith("javascript:"):
            continue
        full_url = urljoin(base_url, val)
        if not full_url.startswith(("http://", "https://")):
            continue
        lower = full_url.lower()
        if any(pat in lower for pat in _IGNORE_URL_PATTERNS):
            continue
        return full_url
    return ""


def _extract_link_and_title(item: Tag, base_url: str) -> tuple[str, str]:
    """단일 카드 아이템에서 상세 URL과 대표 제목(상품명)을 추출합니다."""
    url = _read_link_from_tag(item, base_url)
    if not url:
        for child in item.find_all(True):
            url = _read_link_from_tag(child, base_url)
            if url:
                break

    title = ""
    # 이미지 alt나 제목성 클래스 우선
    for sel in (
        "[class*='name']",
        "[class*='title']",
        "[class*='prd']",
        "h1",
        "h2",
        "h3",
        "h4",
        "strong",
    ):
        el = item.select_one(sel)
        if el:
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if 2 <= len(txt) <= 120:
                title = txt
                break

    if not title:
        img = item.find("img", alt=True)
        if img and str(img.get("alt", "")).strip():
            title = str(img["alt"]).strip()[:120]

    if not title:
        lines = [
            re.sub(r"\s+", " ", ln).strip()
            for ln in item.get_text("\n").splitlines()
            if ln.strip()
        ]
        for ln in lines:
            if len(ln) >= 3 and not re.fullmatch(r"[\d,원%\s]+", ln):
                title = ln[:120]
                break

    return url, title


def extract_subpage_links(
    raw_html: str,
    base_url: str,
    max_items: int = 0,
) -> list[dict[str, str]]:
    """카테고리/목록 페이지 HTML에서 서브페이지(상세) URL 목록을 추출합니다."""
    soup = BeautifulSoup(raw_html, "lxml")
    base_clean = base_url.split("#")[0].rstrip("/")

    results: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    def _add_entry(url: str, title: str) -> None:
        norm = url.split("#")[0].rstrip("/")
        if not norm or norm == base_clean or norm in seen_urls:
            return
        seen_urls.add(norm)
        results.append({"url": url, "title": title})

    # 1차: 반복 컨테이너 후보에서 상세 링크 추출
    candidates = detect_repeating_containers(soup, search_query="상품", top_k=8)
    best_batch: list[tuple[str, str]] = []
    best_score = -1

    for cand in candidates:
        batch: list[tuple[str, str]] = []
        detail_hits = 0
        for item in cand["items"]:
            url, title = _extract_link_and_title(item, base_url)
            if not url:
                continue
            batch.append((url, title))
            lower = url.lower()
            if any(hint in lower for hint in _DETAIL_PATH_HINTS):
                detail_hits += 1

        if len(batch) < 2:
            continue
        score = detail_hits * 10 + len(batch)
        if score > best_score:
            best_score = score
            best_batch = batch

    for url, title in best_batch:
        _add_entry(url, title)
        if max_items > 0 and len(results) >= max_items:
            return results

    # 2차 Fallback: 페이지 전체에서 상세 URL 힌트를 가진 요소 탐색
    if not results:
        for tag in soup.select("[appprddtlurl], [data-href], [data-url], a[href]"):
            url = _read_link_from_tag(tag, base_url)
            if not url:
                continue
            lower = url.lower()
            if not any(hint in lower for hint in _DETAIL_PATH_HINTS):
                continue
            title = re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip()[:120]
            _add_entry(url, title)
            if max_items > 0 and len(results) >= max_items:
                break

    return results
