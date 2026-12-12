"""Playwright 기반 동적 웹페이지 로딩 및 HTML 경량화 모듈."""

from bs4 import BeautifulSoup, Comment
from playwright.sync_api import sync_playwright

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def fetch_rendered_html(
    url: str,
    headless: bool = True,
    scroll_count: int = 3,
) -> str:
    """Playwright를 사용해 대상 URL의 렌더링된 최종 HTML을 반환합니다.

    Args:
        url: 크롤링할 대상 웹페이지 URL.
        headless: 브라우저 창을 숨김 모드로 실행할지 여부.
        scroll_count: Lazy Loading 콘텐츠 로드를 위한 하단 스크롤 횟수.

    Returns:
        렌더링이 완료된 웹페이지의 전체 HTML 문자열.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            user_agent=DEFAULT_USER_AGENT,
            viewport={"width": 1920, "height": 1080},
            locale="ko-KR",
        )
        page = context.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)

            for _ in range(max(0, scroll_count)):
                page.evaluate("window.scrollTo(0, document.body.scrollHeight);")
                page.wait_for_timeout(1000)

            return page.content()
        finally:
            context.close()
            browser.close()


def clean_html_for_analysis(raw_html: str) -> str:
    """AI 분석 토큰 절약을 위해 불필요한 태그와 주석을 제거한 HTML을 반환합니다.

    Args:
        raw_html: 원본 HTML 문자열.

    Returns:
        script, style, svg, noscript, header, footer, nav 및 주석이 제거된 HTML 문자열.
    """
    soup = BeautifulSoup(raw_html, "lxml")

    for tag_name in ("script", "style", "svg", "noscript", "header", "footer", "nav"):
        for tag in soup.find_all(tag_name):
            tag.decompose()

    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    return str(soup)
