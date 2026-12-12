"""PyQt6 QThread 기반 비동기 웹페이지 분석 및 크롤링 워커."""

from __future__ import annotations

import re

from PyQt6.QtCore import QThread, pyqtSignal

from core.analyzer import DEFAULT_MODEL, _expand_search_keywords, analyze_page_structure
from core.browser import clean_html_for_analysis, fetch_rendered_html
from core.deep_crawler import extract_subpage_links, resolve_category_hierarchy
from core.scraper import extract_items


class AnalyzeWorker(QThread):
    """URL 접속 → HTML 정제 → Gemini 구조 분석을 비동기로 수행하는 워커."""

    status_signal = pyqtSignal(str)
    finished_signal = pyqtSignal(object)
    error_signal = pyqtSignal(str)

    def __init__(
        self,
        url: str,
        headless: bool = True,
        scroll_count: int = 3,
        search_query: str = "",
        cached_raw_html: str = "",
        model_name: str = DEFAULT_MODEL,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.headless = headless
        self.scroll_count = scroll_count
        self.search_query = search_query.strip()
        self.cached_raw_html = cached_raw_html
        self.model_name = model_name or DEFAULT_MODEL

    def run(self) -> None:
        try:
            if self.cached_raw_html:
                self.status_signal.emit("캐시된 페이지 HTML에서 항목 탐색 중...")
                raw_html = self.cached_raw_html
            else:
                self.status_signal.emit("Playwright 브라우저로 페이지 로딩 중...")
                raw_html = fetch_rendered_html(
                    url=self.url,
                    headless=self.headless,
                    scroll_count=self.scroll_count,
                )

            self.status_signal.emit("HTML DOM 정제 중...")
            cleaned_html = clean_html_for_analysis(raw_html)

            if self.search_query:
                self.status_signal.emit(f"Gemini AI로 '{self.search_query}' 항목 구조 분석 중...")
            else:
                self.status_signal.emit("Gemini AI 구조 분석 중...")
            analysis = analyze_page_structure(
                cleaned_html=cleaned_html,
                base_url=self.url,
                model_name=self.model_name,
                search_query=self.search_query,
            )
            analysis["raw_html"] = raw_html
            analysis["url"] = self.url
            analysis["search_query"] = self.search_query
            self.finished_signal.emit(analysis)
        except Exception as exc:
            self.error_signal.emit(f"페이지 분석 중 오류가 발생했습니다: {exc}")


class ScrapeWorker(QThread):
    """선택된 항목 기준으로 전체 데이터를 파싱하는 비동기 워커."""

    progress_signal = pyqtSignal(int)
    finished_signal = pyqtSignal(object)
    error_signal = pyqtSignal(str)

    def __init__(
        self,
        url: str,
        container_selector: str,
        selected_fields: list[dict],
        raw_html: str = "",
        headless: bool = True,
        scroll_count: int = 3,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.url = url
        self.container_selector = container_selector
        self.selected_fields = selected_fields
        self.raw_html = raw_html
        self.headless = headless
        self.scroll_count = scroll_count

    def run(self) -> None:
        try:
            html = self.raw_html
            if not html:
                html = fetch_rendered_html(
                    url=self.url,
                    headless=self.headless,
                    scroll_count=self.scroll_count,
                )

            rows = extract_items(
                html=html,
                container_selector=self.container_selector,
                selected_fields=self.selected_fields,
                base_url=self.url,
                progress_callback=self.progress_signal.emit,
            )
            self.finished_signal.emit(rows)
        except Exception as exc:
            self.error_signal.emit(f"데이터 크롤링 중 오류가 발생했습니다: {exc}")


class DeepCrawlWorker(QThread):
    """카테고리 목록 → 서브페이지 순회 → 별점/리뷰 등 통합 수집 워커."""

    status_signal = pyqtSignal(str)
    progress_signal = pyqtSignal(int)
    finished_signal = pyqtSignal(object)
    error_signal = pyqtSignal(str)

    def __init__(
        self,
        categories: list[dict[str, str]],
        sub_query: str = "별점+리뷰",
        max_items_per_category: int = 10,
        headless: bool = True,
        scroll_count: int = 2,
        model_name: str = DEFAULT_MODEL,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.categories = categories
        self.sub_query = sub_query.strip() or "별점+리뷰"
        self.max_items_per_category = max(0, max_items_per_category)
        self.headless = headless
        self.scroll_count = max(0, scroll_count)
        self.model_name = model_name or DEFAULT_MODEL

    def _matches_sub_query(self, analysis: dict) -> bool:
        """분석된 서브페이지 구조가 사용자가 찾고자 하는 항목(예: 리뷰/별점)과 부합하는지 확인."""
        keywords = _expand_search_keywords(self.sub_query)
        if not keywords:
            return True
        sel = (analysis.get("container_selector") or "").lower()
        fields = analysis.get("fields", [])
        field_names = " ".join(str(f.get("field_name", "")) for f in fields).lower()
        sample_vals = " ".join(str(f.get("sample_value", "")) for f in fields).lower()
        haystack = f"{sel} {field_names} {sample_vals}"

        # 사용자가 리뷰/후기 본문을 요청한 경우, 작성자만 있고 리뷰 본문 필드가 빠진 스키마는 보류
        wants_review_body = any(k in self.sub_query.lower() for k in ("리뷰", "후기", "review", "내용", "본문"))
        if wants_review_body:
            has_review_field = any(
                any(rk in str(f.get("field_name", "")).lower() or rk in str(f.get("selector", "")).lower()
                    for rk in ("리뷰", "review", "내용", "본문", "body", "content", "comment", "text"))
                and str(f.get("sample_value", "")).strip() != ""
                for f in fields
            )
            if not has_review_field:
                return False

        # 사용자가 별점/평점을 요청한 경우, 별점 필드가 실제로 추출 가능할 때만 확정
        wants_rating = any(k in self.sub_query.lower() for k in ("별점", "평점", "rating", "star"))
        if wants_rating:
            has_rating_field = any(
                any(rk in str(f.get("field_name", "")).lower() or rk in str(f.get("selector", "")).lower()
                    for rk in ("별점", "평점", "rating", "star", "score"))
                and str(f.get("sample_value", "")).strip() != ""
                for f in fields
            )
            if not has_rating_field:
                return False

        return any(kw in haystack for kw in keywords)

    @staticmethod
    def _clean_rating_value(raw_rating: str) -> str:
        """별점 문자열에서 숫자(예: 1~5)를 정제해 반환합니다."""
        txt = (raw_rating or "").strip()
        if not txt:
            return ""
        match = re.search(r"\d+(?:\.\d+)?", txt)
        if not match:
            return txt
        num_str = match.group(0)
        try:
            num_val = float(num_str)
            return str(int(num_val)) if num_val.is_integer() else str(num_val)
        except ValueError:
            return num_str

    @staticmethod
    def _normalize_review_row(row: dict[str, str], sub_query: str) -> dict[str, str]:
        """작성자 등 불필요한 필드를 제거하고 요청된 핵심 컬럼(별점, 리뷰내용 등)으로 정리합니다."""
        wants_author = any(k in sub_query for k in ("작성자", "글쓴이", "author", "writer"))
        rating_val = ""
        review_val = ""
        extra: dict[str, str] = {}

        for k, v in row.items():
            kl = k.lower()
            if not wants_author and any(ak in kl for ak in ("작성자", "글쓴이", "author", "writer", "user", "id")):
                continue
            if any(rk in kl for rk in ("별점", "평점", "rating", "star", "score")):
                if not rating_val:
                    rating_val = DeepCrawlWorker._clean_rating_value(v)
                continue
            if any(bk in kl for bk in ("리뷰", "후기", "review", "내용", "본문", "comment", "content", "body")):
                if not review_val:
                    review_val = re.sub(r"\s+", " ", str(v or "")).strip()
                continue
            extra[k] = re.sub(r"\s+", " ", str(v or "")).strip()

        normalized: dict[str, str] = {}
        wants_rating = any(k in sub_query for k in ("별점", "평점", "rating", "star"))
        wants_review = any(k in sub_query for k in ("리뷰", "후기", "review", "내용", "본문"))
        if wants_rating or rating_val:
            normalized["별점"] = rating_val
        if wants_review or review_val:
            normalized["리뷰내용"] = review_val
        if not (wants_rating or wants_review):
            normalized.update(extra)
        return normalized

    def run(self) -> None:
        try:
            all_rows: list[dict[str, str]] = []
            cached_schema: dict | None = None
            total_cats = len(self.categories)
            interrupted = False

            for cat_idx, entry in enumerate(self.categories, start=1):
                if self.isInterruptionRequested():
                    interrupted = True
                    break

                cat_url = entry["url"]
                cat_label = entry.get("category", "").strip()
                self.status_signal.emit(f"[{cat_idx}/{total_cats}] 카테고리 로딩 중: {cat_label or cat_url}")

                cat_html = fetch_rendered_html(
                    url=cat_url,
                    headless=self.headless,
                    scroll_count=self.scroll_count,
                )
                major_cat, mid_cat, sub_cat = resolve_category_hierarchy(
                    explicit_label=cat_label,
                    raw_html=cat_html,
                    url=cat_url,
                )
                display_cat = " > ".join(p for p in (major_cat, mid_cat, sub_cat) if p)

                sub_links = extract_subpage_links(
                    raw_html=cat_html,
                    base_url=cat_url,
                    max_items=self.max_items_per_category,
                )
                if not sub_links:
                    self.status_signal.emit(f"[{display_cat}] 상세 상품 링크를 찾지 못해 건너뜁니다.")
                    continue

                total_items = len(sub_links)
                for item_idx, item_info in enumerate(sub_links, start=1):
                    if self.isInterruptionRequested():
                        interrupted = True
                        break

                    sub_url = item_info["url"]
                    self.status_signal.emit(
                        f"[{display_cat}] ({item_idx}/{total_items}) 서브페이지 수집 중... (누적 {len(all_rows)}건)"
                    )

                    sub_html = fetch_rendered_html(
                        url=sub_url,
                        headless=self.headless,
                        scroll_count=self.scroll_count,
                    )

                    schema_just_discovered = False
                    if cached_schema is None:
                        cleaned = clean_html_for_analysis(sub_html)
                        analysis = analyze_page_structure(
                            cleaned_html=cleaned,
                            base_url=sub_url,
                            model_name=self.model_name,
                            search_query=self.sub_query,
                        )
                        if analysis.get("container_selector") and analysis.get("fields") and self._matches_sub_query(analysis):
                            cached_schema = {
                                "container_selector": analysis["container_selector"],
                                "fields": analysis["fields"],
                            }
                            schema_just_discovered = True
                        else:
                            # 리뷰가 아직 없는 상품일 수 있으므로 캐싱하지 않고 다음 상품 시도
                            continue

                    extracted = extract_items(
                        html=sub_html,
                        container_selector=cached_schema["container_selector"],
                        selected_fields=cached_schema["fields"],
                        base_url=sub_url,
                    )
                    normalized_rows = [self._normalize_review_row(r, self.sub_query) for r in extracted]
                    if schema_just_discovered:
                        wants_rating = any(k in self.sub_query.lower() for k in ("별점", "평점", "rating", "star"))
                        wants_review = any(k in self.sub_query.lower() for k in ("리뷰", "후기", "review", "내용", "본문"))
                        has_real_rating = (not wants_rating) or any(str(nr.get("별점", "")).strip() for nr in normalized_rows)
                        has_real_review = (not wants_review) or any(str(nr.get("리뷰내용", "")).strip() for nr in normalized_rows)
                        if not (has_real_rating and has_real_review):
                            cached_schema = None
                            continue

                    for nr in normalized_rows:
                        merged = {
                            "대분류": major_cat or "미분류",
                            "중분류": mid_cat,
                            "소분류": sub_cat,
                        }
                        merged.update(nr)
                        all_rows.append(merged)

                    overall_pct = int(
                        (((cat_idx - 1) + (item_idx / total_items)) / max(1, total_cats)) * 100
                    )
                    self.progress_signal.emit(min(100, overall_pct))

                if interrupted:
                    break

            if not interrupted:
                self.progress_signal.emit(100)
            self.finished_signal.emit(
                {
                    "rows": all_rows,
                    "total_categories": total_cats,
                    "interrupted": interrupted,
                }
            )
        except Exception as exc:
            self.error_signal.emit(f"심층 크롤링 중 오류가 발생했습니다: {exc}")
