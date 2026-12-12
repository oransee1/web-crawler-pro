"""확정된 CSS 셀렉터 기반 전체 아이템 데이터 파싱 모듈."""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag


_TEXT_FALLBACK_ATTRS: tuple[str, ...] = (
    "rating",
    "data-rating",
    "data-score",
    "score",
    "aria-label",
    "title",
    "alt",
    "value",
    "data-value",
)


def _read_attr_str(target: Tag, attr_name: str) -> str:
    """Tag에서 지정한 속성값을 공백 정리된 문자열로 반환합니다."""
    raw = target.get(attr_name)
    if raw is None:
        return ""
    if isinstance(raw, list):
        raw = " ".join(str(x) for x in raw if x is not None)
    return re.sub(r"\s+", " ", str(raw)).strip()


def extract_field_value(
    item: Tag,
    selector: str,
    attr: str,
    base_url: str = "",
) -> str:
    """단일 아이템 Tag에서 지정된 셀렉터와 속성으로 값을 추출합니다.

    추출 실패 시 예외를 발생시키지 않고 빈 문자열을 반환합니다.
    """
    try:
        sel = (selector or "").strip()
        if not sel or sel in (".", ":scope"):
            target = item
        else:
            target = item.select_one(sel)

        if target is None:
            return ""

        attr_lower = (attr or "text").strip().lower()
        if attr_lower == "href":
            raw_val = (
                _read_attr_str(target, "href")
                or _read_attr_str(target, "data-href")
                or _read_attr_str(target, "data-url")
                or _read_attr_str(target, "appprddtlurl")
                or _read_attr_str(target, "data-link")
            )
            return urljoin(base_url, raw_val) if raw_val and base_url else raw_val

        if attr_lower == "src":
            raw_val = (
                _read_attr_str(target, "src")
                or _read_attr_str(target, "data-src")
                or _read_attr_str(target, "data-original")
                or _read_attr_str(target, "data-lazy-src")
            )
            return urljoin(base_url, raw_val) if raw_val and base_url else raw_val

        if attr_lower != "text":
            explicit_val = _read_attr_str(target, attr_lower)
            if explicit_val:
                return explicit_val

        text = re.sub(r"\s+", " ", target.get_text(" ", strip=True)).strip()
        if text:
            return text

        # 텍스트가 비어 있는 별점/아이콘/배지 요소는 대표 속성값에서 추출
        for fallback_attr in _TEXT_FALLBACK_ATTRS:
            val = _read_attr_str(target, fallback_attr)
            if val:
                return val

        return ""
    except Exception:
        return ""


def extract_items(
    html: str,
    container_selector: str,
    selected_fields: list[dict],
    base_url: str,
    progress_callback: Callable[[int], None] | None = None,
) -> list[dict]:
    """선택된 필드 설정을 기반으로 HTML에서 전체 아이템 데이터를 추출합니다.

    Args:
        html: 렌더링된 웹페이지 HTML.
        container_selector: 반복되는 아이템 컨테이너 CSS 셀렉터.
        selected_fields: 사용자가 선택한 필드 딕셔너리 목록
            (`field_name`, `selector`, `attr` 포함).
        base_url: 상대 URL 변환에 사용할 기준 URL.
        progress_callback: 진행률(0~100)을 전달할 선택적 콜백 함수.

    Returns:
        추출된 아이템 딕셔너리 리스트.
    """
    if not container_selector or not selected_fields:
        return []

    soup = BeautifulSoup(html, "lxml")
    items = soup.select(container_selector)
    total = len(items)
    if total == 0:
        return []

    results: list[dict] = []
    for idx, item in enumerate(items, start=1):
        row: dict[str, str] = {}
        for field in selected_fields:
            field_name = field.get("field_name", "항목")
            selector = field.get("selector", "")
            attr = field.get("attr", "text")
            try:
                row[field_name] = extract_field_value(item, selector, attr, base_url)
            except Exception:
                row[field_name] = ""
        results.append(row)

        if progress_callback is not None:
            pct = int((idx / total) * 100)
            progress_callback(pct)

    return results
