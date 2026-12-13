<div align="center">

# 🕷️ Web Crawler Pro

**AI(Google Gemini) + Playwright 기반의 범용 데스크톱 웹 크롤러 (PyQt6 GUI)**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![PyQt6](https://img.shields.io/badge/GUI-PyQt6-41CD52?style=for-the-badge&logo=qt&logoColor=white)](https://www.riverbankcomputing.com/software/pyqt/)
[![Playwright](https://img.shields.io/badge/Browser-Playwright-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)](https://playwright.dev/python/)
[![Gemini AI](https://img.shields.io/badge/AI-Google%20Gemini-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com/)

복잡한 HTML/CSS 셀렉터를 직접 찾지 않아도, AI가 웹페이지의 반복 구조를 자동으로 분석해 원하는 데이터를 추출하고 CSV·Excel로 저장할 수 있는 데스크톱 크롤링 도구입니다.

</div>

---

## 🖼️ 실행 예시

![실행 예시](images/실행모습.png)

---

## ✨ 주요 기능

- **🤖 AI 기반 자동 DOM 구조 분석 (`core/analyzer.py`)**
  - **Google Gemini Structured Output**을 활용해 반복되는 카드/목록 컨테이너와 추출 가능한 필드(`text`, `href`, `src`)를 자동 탐지합니다.
  - 무료 Gemini 모델 **자동 순환 폴백**을 지원하여 할당량 초과나 오류 발생 시 등록된 다른 무료 모델로 자동 전환합니다.
  - API Key가 없거나 AI 호출이 불가능한 환경에서도 **로컬 휴리스틱 DOM 분석기**가 동작해 기본적인 반복 구조 추출이 가능합니다.

- **🌐 Playwright 동적 페이지 렌더링 (`core/browser.py`)**
  - JavaScript로 동적 렌더링되는 SPA/쇼핑몰 페이지도 실제 Chromium 브라우저로 로딩합니다.
  - **스크롤 횟수(0~20회)** 설정으로 Lazy Loading 콘텐츠를 로드하며, **브라우저 화면 보기** 체크박스로 헤드리스/창 모드를 전환할 수 있습니다.

- **🔎 키워드 기반 항목 탐색**
  - `찾을 항목 검색`에 `리뷰`, `별점`, `게시판`, `가격`, `상품` 등의 키워드를 입력하면 한/영 도메인 유의어를 확장해 해당 영역을 우선 탐색합니다.

- **🕸️ 카테고리 → 서브페이지 2단계 심층 크롤링 (`core/deep_crawler.py`)**
  - 여러 카테고리 URL을 입력하면 각 목록에서 상세/상품 서브페이지 링크를 추출해 순회하며 **별점·리뷰** 등을 하나의 CSV로 통합 수집합니다.
  - 수집 중 언제든 **수집 중단**이 가능합니다.

- **🖥️ 직관적인 PyQt6 데스크톱 UI (`ui/main_window.py`)**
  - **좌측 패널**: 추출할 항목 체크박스 선택, 항목명 더블클릭 수정, 태그/셀렉터 및 샘플 데이터 확인
  - **우측 패널**: 수집 결과 테이블 실시간 미리보기 및 결과 내 키워드 필터링
  - **비동기 처리**: `QThread` 기반 워커(`AnalyzeWorker`, `ScrapeWorker`, `DeepCrawlWorker`)로 UI 멈춤 없이 작업 진행

- **💾 다양한 저장 및 DB 적재 지원**
  - **CSV 저장 (`UTF-8-SIG`)**: Excel에서 한글 깨짐 없이 바로 열 수 있는 인코딩으로 내보냅니다.
  - **Excel 저장 (`.xlsx`)**: `pandas` + `openpyxl` 기반 깔끔한 엑셀 파일 생성을 지원합니다.
  - **PostgreSQL 적재 유틸리티 (`core/db_loader.py`)**: Neon PostgreSQL(`categories`, `products`, `reviews` 테이블)용 데이터 정제 및 적재 모듈을 포함합니다.

---

## 🏗️ 아키텍처 및 프로젝트 구조

```mermaid
flowchart LR
    UI["PyQt6 GUI<br/>(ui/main_window.py)"] --> Workers["QThread Workers<br/>(workers/crawl_workers.py)"]
    Workers --> Browser["Playwright 렌더링<br/>(core/browser.py)"]
    Browser --> Analyzer["Gemini AI / 휴리스틱 분석<br/>(core/analyzer.py)"]
    Analyzer --> Scraper["CSS 셀렉터 파싱<br/>(core/scraper.py)"]
    Workers --> Deep["2단계 심층 크롤링<br/>(core/deep_crawler.py)"]
    Scraper --> Export["CSV / Excel 내보내기<br/>& DB Loader (core/db_loader.py)"]
```

```text
Web Crawler Pro/
├── main.py                     # 애플리케이션 진입점 (QApplication 실행)
├── requirements.txt            # Python 패키지 의존성 목록
├── .env.example                # 환경변수 설정 예시 파일
├── .gitignore                  # Git 제외 규칙 (.env, .venv, *.csv, *.xlsx 등)
├── ui/
│   └── main_window.py          # 메인 GUI, API Key 설정 및 심층 크롤링 다이얼로그
├── workers/
│   └── crawl_workers.py        # 비동기 QThread 워커 (Analyze / Scrape / DeepCrawl)
└── core/
    ├── config.py               # .env 및 GEMINI_API_KEY 로드/저장 관리
    ├── browser.py              # Playwright 페이지 로딩 및 HTML 경량화
    ├── analyzer.py             # Gemini API & 로컬 휴리스틱 DOM 구조 분석 엔진
    ├── scraper.py              # 확정된 CSS 셀렉터 기반 데이터 추출
    ├── deep_crawler.py         # 카테고리 → 상세 페이지 2단계 심층 크롤링 유틸리티
    └── db_loader.py            # PostgreSQL(categories/products/reviews) 정제 및 적재
```

---

## 🛠️ 기술 스택

| 구분 | 기술 / 라이브러리 | 용도 |
| :--- | :--- | :--- |
| **GUI** | `PyQt6` | 데스크톱 인터페이스, 테이블/필터링, 다이얼로그, 비동기 시그널 |
| **브라우저 자동화** | `Playwright` | 동적 웹페이지 렌더링, 스크롤 및 Lazy Loading 처리 |
| **HTML 파싱** | `BeautifulSoup4`, `lxml` | DOM 정제, 반복 구조 탐색 및 CSS 셀렉터 데이터 추출 |
| **AI 엔진** | `google-genai` | Gemini Structured Output 기반 페이지 구조 및 필드 추론 |
| **데이터 처리/저장** | `pandas`, `openpyxl` | 데이터프레임 변환, CSV(`UTF-8-SIG`) 및 Excel(`.xlsx`) 내보내기 |
| **환경 관리** | `python-dotenv` | `.env` 파일 기반 API 키 및 환경변수 관리 |

---

## 🚀 시작하기

### 1. 저장소 클론 및 가상환경 생성

```bash
git clone https://github.com/oransee1/web-crawler-pro.git
cd web-crawler-pro

python -m venv .venv
```

**가상환경 활성화:**
```powershell
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1
```
```bash
# macOS / Linux
source .venv/bin/activate
```

### 2. 의존성 패키지 및 브라우저 설치

```bash
pip install -r requirements.txt
playwright install chromium
```

### 3. Gemini API Key 설정 (선택/권장)

[Google AI Studio](https://aistudio.google.com/apikey)에서 무료 Gemini API Key를 발급받은 뒤, 아래 두 가지 방법 중 하나로 설정합니다.

- **방법 A (GUI에서 설정)**: 프로그램 실행 후 상단의 **API Key 설정** 버튼을 눌러 입력하면 프로젝트 루트의 `.env` 파일에 자동 저장됩니다.
- **방법 B (직접 `.env` 생성)**:
  ```bash
  cp .env.example .env
  ```
  `.env` 파일을 열어 발급받은 키를 입력합니다:
  ```env
  GEMINI_API_KEY=your_free_gemini_api_key_here
  ```

### 4. 애플리케이션 실행

```bash
python main.py
```

---

## 📖 사용 방법

### 일반 단일 페이지 크롤링
1. **URL 입력 & 분석**: 상단에 대상 URL을 입력하고 스크롤 횟수를 지정한 뒤 **`1. 웹페이지 구조 분석`**을 클릭합니다. (특정 영역만 찾고 싶다면 `찾을 항목 검색`에 키워드를 입력하세요.)
2. **항목 선택 및 수정**: 좌측 테이블에서 수집할 항목을 체크합니다. 항목명을 더블클릭해 원하는 컬럼명으로 바꿀 수 있습니다.
3. **크롤링 및 저장**: **`2. 선택 항목 크롤링 실행`**을 눌러 우측 테이블에서 결과를 확인한 뒤, 하단의 **`CSV 저장 (UTF-8-SIG)`** 또는 **`Excel 저장 (.xlsx)`**으로 저장합니다.

### 카테고리 → 서브페이지 심층 크롤링
1. 상단 검색 바의 **`카테고리→서브 크롤링`** 버튼을 클릭합니다.
2. `카테고리명 | URL` 또는 `URL` 형식으로 여러 카테고리를 입력하고, 서브페이지에서 수집할 항목(기본값: `별점+리뷰`)과 카테고리당 최대 상품 수를 설정합니다.
3. 실행 시 각 카테고리의 상세 페이지를 순회하며 수집한 데이터를 하나의 통합 CSV 파일로 저장합니다.

---

## ⚠️ 참고 사항

- `.env` 파일과 `.venv/`, 크롤링 결과 파일(`*.csv`, `*.xlsx`)은 `.gitignore`에 등록되어 Git 저장소에 업로드되지 않습니다.
- 웹페이지 크롤링 시 대상 사이트의 이용약관 및 `robots.txt` 정책을 준수해 주세요.
