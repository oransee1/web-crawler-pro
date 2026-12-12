"""Gemini API 및 로컬 휴리스틱 폴백 기반 DOM 구조 분석 엔진."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Literal

from bs4 import BeautifulSoup, Tag
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from core.config import get_gemini_api_key
from core.scraper import extract_field_value

DEFAULT_MODEL = "gemini-3.5-flash-lite"
FREE_GEMINI_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.1-flash-lite-preview",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-4-argon",
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-3.1-pro-preview",
    "gemini-pro-latest",
)
# 하위 호환용 별칭
FALLBACK_MODELS = FREE_GEMINI_MODELS

_AUTH_ERROR_MARKERS = ("API_KEY_INVALID", "INVALID_ARGUMENT", "PERMISSION_DENIED", "401", "403")


class ExtractedFieldSchema(BaseModel):
    """Gemini Structured Output용 개별 필드 스키마."""

    field_name: str = Field(
        description="사람이 이해하기 쉬운 항목명 (예: 상품명, 판매가, 할인율, 상세링크, 썸네일이미지)"
    )
    selector: str = Field(
        description="container_selector 내부 기준 상대 CSS 셀렉터 (아이템 자체면 빈 문자열 또는 :scope)"
    )
    attr: Literal["text", "href", "src"] = Field(
        description="추출할 속성 종류: text, href, src 중 하나"
    )
    sample_value: str = Field(
        description="첫 번째 아이템에서 추출된 실제 샘플 텍스트 또는 URL"
    )


class PageStructureSchema(BaseModel):
    """Gemini Structured Output용 페이지 구조 스키마."""

    container_selector: str = Field(
        description="반복되는 개별 아이템(카드/행)의 CSS 셀렉터"
    )
    fields: list[ExtractedFieldSchema] = Field(
        description="아이템 내부에서 추출 가능한 데이터 항목 리스트"
    )


def _escape_css_ident(ident: str) -> str:
    """CSS 셀렉터에서 특수문자가 포함된 클래스/ID를 안전하게 이스케이프합니다."""
    return re.sub(r"([^a-zA-Z0-9_-])", r"\\\1", ident)


def _build_element_selector(tag: Tag) -> str:
    """단일 Tag에 대한 간결한 CSS 셀렉터 조각을 생성합니다."""
    tag_id = tag.get("id")
    if isinstance(tag_id, str) and tag_id.strip():
        return f"{tag.name}#{_escape_css_ident(tag_id.strip())}"

    classes = [
        c.strip()
        for c in (tag.get("class") or [])
        if isinstance(c, str) and c.strip() and not re.match(r"^(active|on|selected|hover|first|last|odd|even)$", c.strip(), re.I)
    ]
    if classes:
        cls_str = ".".join(_escape_css_ident(c) for c in classes[:2])
        return f"{tag.name}.{cls_str}"
    return tag.name


def _build_container_selector(parent: Tag, child_tag_name: str, common_classes: tuple[str, ...]) -> str:
    """부모 요소와 반복 자식 패턴으로 CSS 셀렉터를 구성합니다."""
    parent_sel = _build_element_selector(parent)
    if common_classes:
        cls_str = ".".join(_escape_css_ident(c) for c in common_classes[:2])
        child_sel = f"{child_tag_name}.{cls_str}"
    else:
        child_sel = child_tag_name

    # 부모에 id나 class가 있으면 직계 자식 셀렉터로 특정
    if "#" in parent_sel or "." in parent_sel:
        return f"{parent_sel} > {child_sel}"

    # 조상 중 id 또는 class가 있는 가장 가까운 조상을 찾아 직계 경로로 문맥 부여
    chain: list[str] = [parent_sel]
    for ancestor in parent.parents:
        if not isinstance(ancestor, Tag) or ancestor.name in ("[document]", "html", "body"):
            break
        anc_sel = _build_element_selector(ancestor)
        chain.append(anc_sel)
        if "#" in anc_sel or "." in anc_sel:
            chain.reverse()
            return " > ".join(chain) + f" > {child_sel}"

    return f"{parent_sel} > {child_sel}"


_SEARCH_SYNONYMS: dict[str, tuple[str, ...]] = {
    "리뷰": ("review", "reviews", "후기", "평점", "별점", "rating", "comment"),
    "후기": ("review", "reviews", "리뷰", "평점", "별점"),
    "별점": ("rating", "rate", "star", "stars", "score", "평점", "점수"),
    "평점": ("rating", "rate", "star", "stars", "score", "별점", "점수"),
    "게시판": ("board", "bbs", "post", "posts", "article", "notice", "forum", "community", "글"),
    "공지": ("notice", "announcement", "board"),
    "댓글": ("comment", "comments", "reply", "replies", "리뷰"),
    "상품": ("product", "products", "item", "items", "goods", "deal"),
    "가격": ("price", "cost", "sale", "discount", "원"),
    "뉴스": ("news", "article", "headline", "press", "기사"),
    "문의": ("qna", "faq", "question", "inquiry", "질문"),
    "질문": ("qna", "faq", "question", "inquiry", "문의"),
}


def _expand_search_keywords(search_query: str) -> list[str]:
    """사용자 검색어를 토큰화하고 한/영 웹 도메인 유의어를 확장합니다."""
    raw_tokens = [
        tok.strip().lower()
        for tok in re.split(r"[\s,;/+]+", search_query or "")
        if tok.strip()
    ]
    expanded: list[str] = []
    seen: set[str] = set()
    for tok in raw_tokens:
        if tok not in seen:
            seen.add(tok)
            expanded.append(tok)
        for key, syns in _SEARCH_SYNONYMS.items():
            if key in tok or tok in key:
                for s in (key, *syns):
                    if s not in seen:
                        seen.add(s)
                        expanded.append(s)
    return expanded


def _extract_context_hint(parent: Tag) -> str:
    """컨테이너 부모 및 인접 제목 요소에서 영역 설명 힌트를 추출합니다."""
    hints: list[str] = []
    for attr in ("id", "aria-label", "title"):
        val = parent.get(attr)
        if isinstance(val, str) and val.strip():
            hints.append(val.strip())
    classes = parent.get("class") or []
    if classes:
        hints.append(" ".join(str(c) for c in classes[:4]))

    # 직전 형제 또는 부모의 제목(h1~h4, caption, strong) 탐색
    prev = parent.find_previous_sibling(["h1", "h2", "h3", "h4", "caption", "p", "div"])
    if isinstance(prev, Tag):
        txt = prev.get_text(" ", strip=True)
        if txt and len(txt) <= 80:
            hints.append(txt)
    if isinstance(parent.parent, Tag):
        heading = parent.parent.find(["h1", "h2", "h3", "h4", "caption"])
        if isinstance(heading, Tag):
            txt = heading.get_text(" ", strip=True)
            if txt and len(txt) <= 80:
                hints.append(txt)

    return " | ".join(dict.fromkeys(hints))[:200]


def detect_repeating_containers(
    soup: BeautifulSoup,
    search_query: str = "",
    top_k: int = 5,
) -> list[dict]:
    """동일 부모 아래 유사한 자식 요소가 3개 이상 반복되는 컨테이너 후보들을 탐지합니다.

    search_query가 주어지면 클래스/ID/인접 제목/샘플 텍스트와의 연관도를 가중치로 반영합니다.
    """
    keywords = _expand_search_keywords(search_query)
    scored_candidates: list[dict] = []
    seen_selectors: set[str] = set()

    for parent in soup.find_all(["ul", "ol", "div", "section", "tbody", "dl", "main"]):
        direct_children = [c for c in parent.find_all(recursive=False) if isinstance(c, Tag)]
        parent_attr_lower = " ".join(
            [str(parent.get("id") or ""), *(str(c) for c in (parent.get("class") or []))]
        ).lower()
        is_list_parent = parent.name in ("ul", "ol", "tbody", "dl") or any(
            lk in parent_attr_lower for lk in ("list", "items", "reviews", "comments", "posts", "cards")
        )
        is_sub_header = any(hk in parent_attr_lower for hk in ("head", "header", "title", "meta", "rating", "star"))
        has_kw_in_parent = bool(
            keywords and is_list_parent and not is_sub_header and any(kw in parent_attr_lower for kw in keywords)
        )
        min_items = 1 if has_kw_in_parent else 3
        if len(direct_children) < min_items:
            continue

        # (태그명, 주요 클래스 튜플)로 그룹화; 클래스가 다를 경우 태그명 단독 그룹도 고려
        groups: dict[tuple[str, tuple[str, ...]], list[Tag]] = defaultdict(list)
        tag_groups: dict[str, list[Tag]] = defaultdict(list)

        for child in direct_children:
            if child.name in ("script", "style", "br", "hr"):
                continue
            classes = tuple(
                sorted(
                    c.strip()
                    for c in (child.get("class") or [])
                    if isinstance(c, str) and c.strip()
                )[:2]
            )
            groups[(child.name, classes)].append(child)
            tag_groups[child.name].append(child)

        candidates: list[tuple[tuple[str, tuple[str, ...]], list[Tag]]] = list(groups.items())
        for t_name, t_items in tag_groups.items():
            if len(t_items) >= min_items:
                candidates.append(((t_name, ()), t_items))

        context_hint = _extract_context_hint(parent)

        for (c_tag, c_classes), items in candidates:
            if len(items) < min_items:
                continue

            # 의미 있는 텍스트/링크를 포함한 아이템인지 평가
            text_lengths = [len(it.get_text(" ", strip=True)) for it in items[:10]]
            non_empty = sum(1 for ln in text_lengths if ln >= 4)
            if non_empty < max(min_items if min_items == 1 else 2, len(text_lengths) // 2):
                continue

            avg_text = sum(text_lengths) / len(text_lengths)
            if avg_text < 6 or avg_text > 3000:
                continue

            has_links = sum(1 for it in items[:10] if it.find("a", href=True))
            has_imgs = sum(1 for it in items[:10] if it.find("img"))
            avg_html_len = sum(len(str(it)) for it in items[:5]) / min(5, len(items))
            if avg_html_len > 25000:
                continue

            selector = _build_container_selector(parent, c_tag, c_classes)
            if selector in seen_selectors:
                continue

            try:
                matched = soup.select(selector)
            except Exception:
                continue

            if len(matched) < min_items:
                continue

            seen_selectors.add(selector)

            base_score = (
                min(len(matched), 100) * 1.5
                + min(avg_text, 250) * 0.25
                + (has_links / min(10, len(items))) * 25.0
                + (has_imgs / min(10, len(items))) * 15.0
                + (10.0 if c_classes else 0.0)
            )

            search_bonus = 0.0
            search_hits = 0
            if keywords:
                ctx_lower = context_hint.lower()
                sel_lower = selector.lower()
                sample_text_lower = " ".join(
                    it.get_text(" ", strip=True)[:300] for it in matched[:3]
                ).lower()
                for kw in keywords:
                    if kw in ctx_lower:
                        search_bonus += 120.0
                        search_hits += 1
                    if kw in sel_lower:
                        search_bonus += 100.0
                        search_hits += 1
                    if kw in sample_text_lower:
                        search_bonus += 40.0
                        search_hits += 1

            scored_candidates.append(
                {
                    "selector": selector,
                    "items": matched,
                    "base_score": base_score,
                    "search_bonus": search_bonus,
                    "search_hits": search_hits,
                    "context": context_hint,
                }
            )

    scored_candidates.sort(
        key=lambda c: (c["search_bonus"], c["base_score"]),
        reverse=True,
    )
    return scored_candidates[:top_k]


def detect_repeating_container(
    soup: BeautifulSoup,
    search_query: str = "",
) -> tuple[str, list[Tag]]:
    """동일 부모 아래 유사한 자식 요소가 3개 이상 반복되는 가장 유력한 컨테이너를 탐지합니다.

    Returns:
        (container_selector, matched_items) 튜플. 탐지 실패 시 ("", []).
    """
    candidates = detect_repeating_containers(soup, search_query=search_query, top_k=1)
    if not candidates:
        return "", []
    return candidates[0]["selector"], candidates[0]["items"]


def _trim_sample_html(tag: Tag, max_chars: int = 3500) -> str:
    """샘플 아이템 HTML에서 불필요한 대용량 속성을 제거하고 길이를 제한합니다."""
    clone = BeautifulSoup(str(tag), "lxml")
    for el in clone.find_all(True):
        if el.has_attr("style"):
            del el["style"]
        for attr_name in ("src", "data-src", "href"):
            val = el.get(attr_name)
            if isinstance(val, str) and val.startswith("data:"):
                el[attr_name] = "data:..."
    html_str = clone.decode_contents() if clone.body is None else clone.body.decode_contents()
    if len(html_str) > max_chars:
        return html_str[:max_chars] + "\n<!-- ... truncated ... -->"
    return html_str


def _resolve_tag_name(item: Tag, selector: str) -> str:
    """아이템 내부에서 셀렉터가 가리키는 실제 HTML 태그명을 반환합니다."""
    sel = (selector or "").strip()
    if not sel or sel in (".", ":scope"):
        return item.name
    try:
        target = item.select_one(sel)
        if target is not None:
            return target.name
    except Exception:
        pass
    # 셀렉터 마지막 토큰에서 태그명 추론
    last_part = re.split(r"[\s>+~]+", sel)[-1]
    tag_match = re.match(r"^([a-zA-Z0-9_-]+)", last_part)
    return tag_match.group(1) if tag_match else ""


def _heuristic_fallback_analysis(
    container_selector: str,
    items: list[Tag],
    base_url: str,
) -> dict:
    """Gemini API 사용 불가 시 로컬 휴리스틱으로 반복 아이템의 필드를 추론합니다."""
    if not items:
        return {
            "container_selector": "",
            "item_count": 0,
            "fields": [],
            "mode": "fallback",
        }

    first = items[0]
    fields: list[dict] = []
    used_selectors: set[str] = set()

    # 1. 제목/주요 텍스트 후보 (h1~h4, strong, .title, .name 등)
    for tag_sel in ["h1", "h2", "h3", "h4", "[class*='title']", "[class*='name']", "strong", "a"]:
        el = first.select_one(tag_sel)
        if el and el.get_text(" ", strip=True):
            sel = _build_relative_selector(first, el)
            if sel not in used_selectors:
                used_selectors.add(sel)
                fields.append(
                    {
                        "field_name": "제목/이름",
                        "selector": sel,
                        "attr": "text",
                        "tag_name": el.name,
                        "sample_value": el.get_text(" ", strip=True)[:120],
                    }
                )
                break

    # 2. 가격/수치 패턴 후보
    for el in first.find_all(["span", "strong", "em", "div", "p"]):
        txt = el.get_text(" ", strip=True)
        if txt and re.search(r"(\d{1,3}(,\d{3})+|\d+\s*원|\$\s*\d+|%)", txt) and len(txt) <= 40:
            sel = _build_relative_selector(first, el)
            if sel not in used_selectors:
                used_selectors.add(sel)
                fields.append(
                    {
                        "field_name": "가격/수치",
                        "selector": sel,
                        "attr": "text",
                        "tag_name": el.name,
                        "sample_value": txt,
                    }
                )
                break

    # 3. 상세 링크 (a[href])
    link_el = first.select_one("a[href]")
    if link_el:
        sel = _build_relative_selector(first, link_el)
        sample_href = extract_field_value(first, sel, "href", base_url)
        fields.append(
            {
                "field_name": "상세링크",
                "selector": sel,
                "attr": "href",
                "tag_name": link_el.name,
                "sample_value": sample_href,
            }
        )

    # 4. 이미지 (img)
    img_el = first.select_one("img")
    if img_el:
        sel = _build_relative_selector(first, img_el)
        sample_src = extract_field_value(first, sel, "src", base_url)
        fields.append(
            {
                "field_name": "이미지",
                "selector": sel,
                "attr": "src",
                "tag_name": img_el.name,
                "sample_value": sample_src,
            }
        )

    # 최소 1개 텍스트 필드 보장
    if not fields:
        fields.append(
            {
                "field_name": "텍스트",
                "selector": "",
                "attr": "text",
                "tag_name": first.name,
                "sample_value": first.get_text(" ", strip=True)[:120],
            }
        )

    return {
        "container_selector": container_selector,
        "item_count": len(items),
        "fields": fields,
        "mode": "fallback",
    }


def _build_relative_selector(root: Tag, target: Tag) -> str:
    """컨테이너(root) 내부 기준 target 요소의 상대 CSS 셀렉터를 생성합니다."""
    if root is target:
        return ""
    classes = [
        c.strip()
        for c in (target.get("class") or [])
        if isinstance(c, str) and c.strip()
    ]
    if classes:
        cls_sel = f"{target.name}.{'.'.join(_escape_css_ident(c) for c in classes[:2])}"
        try:
            if root.select_one(cls_sel) is target:
                return cls_sel
        except Exception:
            pass

    # 부모-자식 경로 기반 셀렉터
    parts: list[str] = []
    cur: Tag | None = target
    while cur is not None and cur is not root:
        part = _build_element_selector(cur)
        parts.append(part)
        cur = cur.parent if isinstance(cur.parent, Tag) else None
    parts.reverse()
    return " > ".join(parts)


def analyze_page_structure(
    cleaned_html: str,
    base_url: str = "",
    model_name: str = DEFAULT_MODEL,
    search_query: str = "",
) -> dict:
    """정제된 HTML에서 반복 컨테이너를 탐지하고 Gemini API로 추출 필드를 분석합니다.

    search_query가 주어지면 해당 키워드(예: 리뷰, 게시판, 가격 등)와 연관된 영역과
    항목을 우선적으로 탐색하여 반환합니다.

    API 키 누락, 할당량 초과, 네트워크 오류 시 로컬 휴리스틱 폴백 결과를 반환하며
    `warning` 필드에 사유를 담아 전달합니다.

    Returns:
        {
            "container_selector": str,
            "item_count": int,
            "fields": list[dict],
            "mode": "gemini" | "fallback",
            "warning": str | None,
        }
    """
    soup = BeautifulSoup(cleaned_html, "lxml")
    query_clean = (search_query or "").strip()
    candidates = detect_repeating_containers(soup, search_query=query_clean, top_k=3)

    if not candidates:
        return {
            "container_selector": "",
            "item_count": 0,
            "fields": [],
            "mode": "fallback",
            "warning": "페이지에서 3개 이상 반복되는 리스트/카드 패턴을 찾지 못했습니다.",
        }

    top_candidate = candidates[0]
    detected_selector = top_candidate["selector"]
    items = top_candidate["items"]

    # .env 재로드 후 API 키 확인
    api_key = get_gemini_api_key()

    if not api_key:
        result = _heuristic_fallback_analysis(detected_selector, items, base_url)
        warn = "GEMINI_API_KEY가 설정되지 않아 로컬 휴리스틱 모드로 분석했습니다."
        if query_clean and top_candidate["search_hits"] == 0:
            warn += f" ('{query_clean}' 직접 일치 영역을 찾지 못해 기본 영역을 표시합니다.)"
        result["warning"] = warn
        return result

    if query_clean and len(candidates) > 1:
        candidate_blocks = []
        for idx, cand in enumerate(candidates, start=1):
            snippets = "\n".join(
                f"  <!-- Sample {s_idx + 1} -->\n  {_trim_sample_html(it, max_chars=2200)}"
                for s_idx, it in enumerate(cand["items"][:2])
            )
            ctx_info = f" | 주변 힌트: {cand['context']}" if cand["context"] else ""
            candidate_blocks.append(
                f"[후보 {idx}] selector: `{cand['selector']}` (총 {len(cand['items'])}개{ctx_info})\n{snippets}"
            )
        sample_section = "\n\n".join(candidate_blocks)
        prompt = (
            f"사용자가 이 웹페이지에서 특별히 찾고자 하는 항목/영역: **'{query_clean}'**\n\n"
            "아래는 페이지에서 탐지된 반복 컨테이너 후보들과 샘플 HTML입니다.\n"
            f"1. 후보 중 **'{query_clean}'** 목적에 가장 잘 부합하는 컨테이너의 `container_selector`를 선택하세요.\n"
            "2. 해당 컨테이너 내부에서 수집 가능한 유용한 항목(`fields`)을 추출하세요.\n"
            "3. 각 `selector`는 반드시 `container_selector` 내부 기준의 상대 CSS 셀렉터여야 합니다. 아이템 태그 자체이면 빈 문자열 `\"\"`을 사용하세요.\n"
            "4. `attr`는 `text`, `href`, `src` 중 하나만 사용하세요.\n"
            "5. `sample_value`는 첫 번째 샘플 아이템에서 실제로 추출되는 텍스트 또는 URL을 적으세요.\n\n"
            f"후보 HTML:\n```html\n{sample_section}\n```"
        )
    else:
        sample_snippets = "\n\n".join(
            f"<!-- Item {idx + 1} -->\n{_trim_sample_html(item)}"
            for idx, item in enumerate(items[:3])
        )
        target_instruction = (
            f"특히 사용자가 찾고자 하는 대상/항목은 **'{query_clean}'**이므로 관련 필드를 빠짐없이 우선 포함하세요.\n"
            if query_clean
            else ""
        )
        prompt = (
            "다음은 웹페이지에서 반복되는 리스트/카드 컨테이너의 상위 샘플 HTML입니다.\n"
            f"현재 탐지된 컨테이너 CSS 셀렉터: `{detected_selector}` (총 {len(items)}개 아이템)\n"
            f"{target_instruction}\n"
            "아래 지침에 따라 데이터를 추출하기 위한 JSON 스키마를 작성하세요:\n"
            "1. `container_selector`는 가능한 한 위 탐지된 셀렉터를 유지하되, 더 정확한 셀렉터가 명확할 때만 수정하세요.\n"
            "2. `fields`에는 이 아이템에서 수집할 만한 유용한 항목(예: 상품명/제목, 가격, 할인율, 작성자/언론사, 날짜, 상세링크, 썸네일이미지 등)을 모두 포함하세요.\n"
            "3. 각 `selector`는 반드시 `container_selector` 내부 기준의 상대 CSS 셀렉터여야 합니다. 아이템 태그 자체의 속성(예: `li > a`가 아니라 `li` 자체가 `a`인 경우)이면 빈 문자열 `\"\"`을 사용하세요.\n"
            "4. `attr`는 `text`, `href`, `src` 중 하나만 사용하세요.\n"
            "5. `sample_value`는 첫 번째 샘플 아이템에서 실제로 추출되는 텍스트 또는 URL을 적으세요.\n\n"
            f"샘플 HTML:\n```html\n{sample_snippets}\n```"
        )

    try:
        client = genai.Client(api_key=api_key)
        preferred = (model_name or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        models_to_try = [preferred] + [m for m in FREE_GEMINI_MODELS if m != preferred]
        response = None
        used_model = preferred
        last_exc: Exception | None = None
        for candidate_model in models_to_try:
            try:
                response = client.models.generate_content(
                    model=candidate_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=PageStructureSchema,
                        temperature=0.1,
                    ),
                )
                used_model = candidate_model
                break
            except Exception as exc:
                last_exc = exc
                err_upper = str(exc).upper()
                # 인증/키 오류는 다른 모델로 재시도해도 동일하므로 즉시 중단
                if any(marker in err_upper for marker in _AUTH_ERROR_MARKERS) and "NOT_FOUND" not in err_upper:
                    raise
                # 할당량 초과(429/RESOURCE_EXHAUSTED), 일시적 과부하(503/UNAVAILABLE), 미지원/404 등은 다음 무료 모델로 자동 전환
                continue

        if response is None:
            raise last_exc or RuntimeError("사용 가능한 Gemini 모델 응답을 받지 못했습니다.")

        parsed = PageStructureSchema.model_validate_json(response.text)
        final_selector = parsed.container_selector.strip() or detected_selector

        # 단일 태그명("div", "li" 등)이나 비정상적으로 광범위한 셀렉터 차단
        is_bare_tag = bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9]*", final_selector))
        if is_bare_tag:
            final_selector = detected_selector

        try:
            final_items = soup.select(final_selector)
        except Exception:
            final_items = []

        if not final_items or (len(final_items) > max(100, len(items) * 5)):
            final_selector = detected_selector
            final_items = items

        first_item = final_items[0]
        verified_fields: list[dict] = []
        for f in parsed.fields:
            fname = (f.field_name or "").strip()
            if not re.search(r"[0-9A-Za-z가-힣]", fname):
                continue
            actual_sample = extract_field_value(first_item, f.selector, f.attr, base_url)
            tag_name = _resolve_tag_name(first_item, f.selector)
            verified_fields.append(
                {
                    "field_name": fname,
                    "selector": f.selector,
                    "attr": f.attr,
                    "tag_name": tag_name,
                    "sample_value": actual_sample or f.sample_value,
                }
            )

        if not verified_fields:
            fallback_res = _heuristic_fallback_analysis(final_selector, final_items, base_url)
            fallback_res["warning"] = "AI 응답 필드가 유효하지 않아 로컬 휴리스틱 결과로 대체했습니다."
            return fallback_res

        return {
            "container_selector": final_selector,
            "item_count": len(final_items),
            "fields": verified_fields,
            "mode": "gemini",
            "model_used": used_model,
            "warning": None,
        }

    except Exception as exc:
        result = _heuristic_fallback_analysis(detected_selector, items, base_url)
        result["warning"] = f"Gemini API 호출 오류로 로컬 휴리스틱 모드로 전환되었습니다: {exc}"
        return result
