"""PyQt6 메인 GUI 윈도우 및 이벤트 핸들링 모듈."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.analyzer import DEFAULT_MODEL, FREE_GEMINI_MODELS
from core.config import get_gemini_api_key, save_gemini_api_key
from core.deep_crawler import parse_category_entries
from workers.crawl_workers import AnalyzeWorker, DeepCrawlWorker, ScrapeWorker


class ApiKeyDialog(QDialog):
    """무료 Gemini API Key 입력 및 .env 저장 다이얼로그."""

    def __init__(self, current_key: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("무료 Gemini API Key 설정")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        desc = QLabel(
            "Google AI Studio(https://aistudio.google.com/apikey)에서 발급받은\n"
            "무료 Gemini API Key를 입력하세요. 저장 시 프로젝트 폴더의 .env 파일에 보관됩니다."
        )
        desc.setWordWrap(True)
        layout.addWidget(desc)

        input_row = QHBoxLayout()
        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("AIzaSy... 형태의 Gemini API Key 입력")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_input.setText(current_key)

        self.toggle_btn = QPushButton("보기")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.toggled.connect(self._on_toggle_visibility)

        input_row.addWidget(self.key_input, stretch=1)
        input_row.addWidget(self.toggle_btn)
        layout.addLayout(input_row)

        btn_row = QHBoxLayout()
        self.delete_btn = QPushButton("키 삭제")
        self.delete_btn.clicked.connect(self._on_delete)
        self.cancel_btn = QPushButton("취소")
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("저장")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)

        btn_row.addWidget(self.delete_btn)
        btn_row.addStretch()
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

    def _on_toggle_visibility(self, checked: bool) -> None:
        self.key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )
        self.toggle_btn.setText("숨김" if checked else "보기")

    def _on_delete(self) -> None:
        save_gemini_api_key("")
        self.key_input.clear()
        self.accept()

    def _on_save(self) -> None:
        new_key = self.key_input.text().strip()
        if not new_key:
            QMessageBox.warning(self, "입력 오류", "저장할 Gemini API Key를 입력해 주세요.")
            return
        save_gemini_api_key(new_key)
        self.accept()


class DeepCrawlDialog(QDialog):
    """여러 카테고리를 순회하며 서브페이지의 별점/리뷰를 모아 수집하는 설정 다이얼로그."""

    def __init__(
        self,
        initial_url: str = "",
        initial_query: str = "별점+리뷰",
        scroll_count: int = 2,
        show_browser: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("카테고리 → 서브페이지 심층 크롤링")
        self.setMinimumSize(640, 440)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        guide = QLabel(
            "한 줄에 하나씩 '카테고리명 | URL' 또는 'URL'을 입력하세요.\n"
            "각 카테고리의 상품/상세 서브페이지로 이동해 별점과 리뷰를 모아 하나의 CSV로 합칩니다."
        )
        guide.setWordWrap(True)
        layout.addWidget(guide)

        self.categories_edit = QPlainTextEdit()
        self.categories_edit.setPlaceholderText(
            "예시:\n"
            "여성의류-점퍼 | https://www.halfclub.com/categories/...\n"
            "여성의류-자켓 | https://www.halfclub.com/categories/32540\n"
            "여성의류-코트 | https://www.halfclub.com/categories/..."
        )
        if initial_url:
            self.categories_edit.setPlainText(initial_url)
        layout.addWidget(self.categories_edit, stretch=1)

        query_row = QHBoxLayout()
        query_row.addWidget(QLabel("서브페이지에서 찾을 항목:"))
        self.sub_query_input = QLineEdit(initial_query or "별점+리뷰")
        self.sub_query_input.setPlaceholderText("예: 별점+리뷰")
        query_row.addWidget(self.sub_query_input, stretch=1)
        layout.addLayout(query_row)

        opts_row = QHBoxLayout()
        opts_row.addWidget(QLabel("카테고리당 최대 상품 수:"))
        self.max_items_spin = QSpinBox()
        self.max_items_spin.setRange(0, 500)
        self.max_items_spin.setValue(5)
        self.max_items_spin.setSpecialValueText("전체")
        self.max_items_spin.setToolTip("0으로 설정하면 카테고리 페이지에서 찾은 모든 상품을 수집합니다.")

        opts_row.addWidget(self.max_items_spin)
        opts_row.addSpacing(12)
        opts_row.addWidget(QLabel("스크롤 횟수:"))
        self.scroll_spin = QSpinBox()
        self.scroll_spin.setRange(0, 20)
        self.scroll_spin.setValue(scroll_count)
        opts_row.addWidget(self.scroll_spin)

        self.show_browser_chk = QCheckBox("브라우저 화면 보기")
        self.show_browser_chk.setChecked(show_browser)
        opts_row.addWidget(self.show_browser_chk)
        opts_row.addStretch(1)
        layout.addLayout(opts_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(self.reject)
        start_btn = QPushButton("심층 크롤링 시작")
        start_btn.setObjectName("primaryBtn")
        start_btn.clicked.connect(self._on_start)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(start_btn)
        layout.addLayout(btn_row)

    def _on_start(self) -> None:
        entries = parse_category_entries(self.categories_edit.toPlainText())
        if not entries:
            QMessageBox.warning(self, "입력 오류", "최소 1개 이상의 유효한 카테고리 URL을 입력해 주세요.")
            return
        self.accept()

    def get_config(self) -> dict:
        return {
            "categories": parse_category_entries(self.categories_edit.toPlainText()),
            "sub_query": self.sub_query_input.text().strip() or "별점+리뷰",
            "max_items": self.max_items_spin.value(),
            "scroll_count": self.scroll_spin.value(),
            "headless": not self.show_browser_chk.isChecked(),
        }


class MainWindow(QMainWindow):
    """Universal AI Web Crawler 메인 윈도우."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Universal AI Web Crawler (PyQt6 + Playwright + Gemini)")
        self.resize(1320, 820)

        self._raw_html: str = ""
        self._analyzed_url: str = ""
        self._analyzed_scroll_count: int = -1
        self._container_selector: str = ""
        self._scraped_rows: list[dict[str, str]] = []
        self._analyze_worker: AnalyzeWorker | None = None
        self._scrape_worker: ScrapeWorker | None = None
        self._deep_worker: DeepCrawlWorker | None = None

        self._init_ui()
        self._apply_styles()

    def _init_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.setSpacing(10)

        # 1. 상단 컨트롤 패널 (Top Bar)
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        url_label = QLabel("대상 URL:")
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.gmarket.co.kr/n/best")
        self.url_input.returnPressed.connect(self._on_analyze_clicked)

        scroll_label = QLabel("스크롤 횟수:")
        self.scroll_spin = QSpinBox()
        self.scroll_spin.setRange(0, 20)
        self.scroll_spin.setValue(3)

        self.show_browser_checkbox = QCheckBox("브라우저 화면 보기")
        self.show_browser_checkbox.setToolTip("체크하면 Playwright 브라우저 창을 띄워 동작을 직접 확인합니다.")

        self.analyze_btn = QPushButton("1. 웹페이지 구조 분석")
        self.analyze_btn.setObjectName("primaryBtn")
        self.analyze_btn.clicked.connect(self._on_analyze_clicked)

        self.clear_page_btn = QPushButton("웹페이지 삭제")
        self.clear_page_btn.setObjectName("dangerBtn")
        self.clear_page_btn.setToolTip("현재 웹페이지 URL과 분석/수집 결과를 모두 초기화하고 새 URL을 입력합니다.")
        self.clear_page_btn.clicked.connect(self._on_clear_page_clicked)

        self.api_key_btn = QPushButton()
        self.api_key_btn.clicked.connect(self._on_api_key_clicked)
        self._refresh_api_key_button()

        top_bar.addWidget(url_label)
        top_bar.addWidget(self.url_input, stretch=1)
        top_bar.addWidget(scroll_label)
        top_bar.addWidget(self.scroll_spin)
        top_bar.addWidget(self.show_browser_checkbox)
        top_bar.addWidget(self.analyze_btn)
        top_bar.addWidget(self.clear_page_btn)
        top_bar.addWidget(self.api_key_btn)
        root_layout.addLayout(top_bar)

        # 1-2. 찾을 항목 검색 바 (Search Bar)
        search_bar = QHBoxLayout()
        search_bar.setSpacing(8)

        search_label = QLabel("찾을 항목 검색:")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(
            "웹페이지에서 찾을 영역/항목 입력 (예: 리뷰, 게시판, 댓글, 가격, 상품명... 비우면 자동 탐지)"
        )
        self.search_input.returnPressed.connect(self._on_analyze_clicked)

        self.search_btn = QPushButton("항목 검색 분석")
        self.search_btn.clicked.connect(self._on_analyze_clicked)

        self.clear_search_btn = QPushButton("검색 초기화")
        self.clear_search_btn.clicked.connect(self._on_clear_search_clicked)

        self.deep_crawl_btn = QPushButton("카테고리→서브 크롤링")
        self.deep_crawl_btn.setToolTip("여러 카테고리 페이지에서 상품 서브페이지로 이동해 별점·리뷰를 하나의 CSV로 수집합니다.")
        self.deep_crawl_btn.clicked.connect(self._on_deep_crawl_clicked)

        self.stop_deep_btn = QPushButton("수집 중단")
        self.stop_deep_btn.setObjectName("dangerBtn")
        self.stop_deep_btn.setVisible(False)
        self.stop_deep_btn.clicked.connect(self._on_stop_deep_clicked)

        model_label = QLabel("AI 엔진:")
        self.model_combo = QComboBox()
        self.model_combo.addItem("자동 순환 (전체 무료 모델)", DEFAULT_MODEL)
        for m_name in FREE_GEMINI_MODELS:
            self.model_combo.addItem(m_name, m_name)
        self.model_combo.setToolTip("할당량 초과 또는 오류 시 등록된 모든 무료 Gemini 모델로 자동 전환됩니다.")

        search_bar.addWidget(search_label)
        search_bar.addWidget(self.search_input, stretch=1)
        search_bar.addWidget(model_label)
        search_bar.addWidget(self.model_combo)
        search_bar.addWidget(self.search_btn)
        search_bar.addWidget(self.clear_search_btn)
        search_bar.addWidget(self.deep_crawl_btn)
        search_bar.addWidget(self.stop_deep_btn)
        root_layout.addLayout(search_bar)

        # 2. 중앙 작업 영역 (QSplitter 좌/우 분할)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 좌측 패널 (추출 항목 선택)
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(8)

        left_header = QHBoxLayout()
        left_title = QLabel("추출 항목 선택 (항목명 더블클릭 수정 가능)")
        left_title.setObjectName("sectionTitle")
        self.item_count_label = QLabel("감지된 아이템: 0개")
        self.item_count_label.setObjectName("badgeLabel")
        left_header.addWidget(left_title)
        left_header.addStretch()
        left_header.addWidget(self.item_count_label)
        left_layout.addLayout(left_header)

        self.fields_table = QTableWidget(0, 4)
        self.fields_table.setHorizontalHeaderLabels(
            ["선택", "항목명 (수정 가능)", "태그명 (셀렉터)", "추출 샘플 데이터"]
        )
        self.fields_table.verticalHeader().setVisible(False)
        self.fields_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.fields_table.setAlternatingRowColors(True)

        fields_header = self.fields_table.horizontalHeader()
        fields_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        fields_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        fields_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        fields_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.fields_table.setColumnWidth(1, 140)
        self.fields_table.setColumnWidth(2, 190)
        left_layout.addWidget(self.fields_table)

        left_btn_bar = QHBoxLayout()
        self.select_all_btn = QPushButton("전체 선택")
        self.select_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        self.deselect_all_btn = QPushButton("전체 해제")
        self.deselect_all_btn.clicked.connect(lambda: self._set_all_checked(False))
        self.scrape_btn = QPushButton("2. 선택 항목 크롤링 실행")
        self.scrape_btn.setObjectName("accentBtn")
        self.scrape_btn.setEnabled(False)
        self.scrape_btn.clicked.connect(self._on_scrape_clicked)

        left_btn_bar.addWidget(self.select_all_btn)
        left_btn_bar.addWidget(self.deselect_all_btn)
        left_btn_bar.addStretch()
        left_btn_bar.addWidget(self.scrape_btn)
        left_layout.addLayout(left_btn_bar)

        # 우측 패널 (수집 결과 미리보기)
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(8)

        right_header = QHBoxLayout()
        right_title = QLabel("수집 결과 미리보기")
        right_title.setObjectName("sectionTitle")
        self.result_filter_input = QLineEdit()
        self.result_filter_input.setPlaceholderText("결과 내 키워드 검색...")
        self.result_filter_input.setClearButtonEnabled(True)
        self.result_filter_input.setFixedWidth(220)
        self.result_filter_input.textChanged.connect(self._filter_result_table)
        self.result_count_label = QLabel("수집 건수: 0건")
        self.result_count_label.setObjectName("badgeLabel")
        right_header.addWidget(right_title)
        right_header.addStretch()
        right_header.addWidget(self.result_filter_input)
        right_header.addWidget(self.result_count_label)
        right_layout.addLayout(right_header)

        self.result_table = QTableWidget(0, 0)
        self.result_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.result_table.setAlternatingRowColors(True)
        self.result_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        right_layout.addWidget(self.result_table)

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 6)

        # 2-2. 하단 크롤링 태그 로그 창 (Log Panel)
        log_panel = QWidget()
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 4, 0, 0)
        log_layout.setSpacing(6)

        log_header = QHBoxLayout()
        log_title = QLabel("크롤링 태그 로그 (수집된 태그 및 셀렉터 기록)")
        log_title.setObjectName("sectionTitle")
        self.clear_log_btn = QPushButton("로그 지우기")
        self.clear_log_btn.clicked.connect(self._on_clear_log_clicked)
        log_header.addWidget(log_title)
        log_header.addStretch()
        log_header.addWidget(self.clear_log_btn)
        log_layout.addLayout(log_header)

        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(5000)
        self.log_view.setPlaceholderText("웹페이지 분석 및 크롤링 시 사용된 HTML 태그/셀렉터 로그가 여기에 기록됩니다.")
        log_layout.addWidget(self.log_view)

        main_v_splitter = QSplitter(Qt.Orientation.Vertical)
        main_v_splitter.addWidget(splitter)
        main_v_splitter.addWidget(log_panel)
        main_v_splitter.setStretchFactor(0, 7)
        main_v_splitter.setStretchFactor(1, 3)
        root_layout.addWidget(main_v_splitter, stretch=1)

        # 3. 하단 상태 및 내보내기 바 (Bottom Bar)
        bottom_bar = QHBoxLayout()
        bottom_bar.setSpacing(10)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(220)

        self.status_label = QLabel("분석 대기 중...")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setMinimumWidth(0)
        self.status_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        self.export_csv_btn = QPushButton("CSV 저장 (UTF-8-SIG)")
        self.export_csv_btn.setEnabled(False)
        self.export_csv_btn.clicked.connect(self._on_export_csv)

        self.export_excel_btn = QPushButton("Excel 저장 (.xlsx)")
        self.export_excel_btn.setEnabled(False)
        self.export_excel_btn.clicked.connect(self._on_export_excel)

        bottom_bar.addWidget(self.progress_bar)
        bottom_bar.addWidget(self.status_label, stretch=1)
        bottom_bar.addWidget(self.export_csv_btn)
        bottom_bar.addWidget(self.export_excel_btn)
        root_layout.addLayout(bottom_bar)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow {
                background-color: #f6f8fa;
            }
            QLabel#sectionTitle {
                font-size: 13px;
                font-weight: bold;
                color: #1f2328;
            }
            QLabel#badgeLabel {
                font-size: 12px;
                font-weight: 600;
                color: #0969da;
                background-color: #ddf4ff;
                padding: 3px 8px;
                border-radius: 10px;
            }
            QLabel#statusLabel {
                color: #57606a;
                font-size: 12px;
            }
            QLineEdit, QSpinBox {
                padding: 6px 8px;
                border: 1px solid #d0d7de;
                border-radius: 6px;
                background-color: #ffffff;
            }
            QTableWidget {
                background-color: #ffffff;
                border: 1px solid #d0d7de;
                border-radius: 6px;
                gridline-color: #eaeef2;
            }
            QPlainTextEdit#logView {
                background-color: #ffffff;
                border: 1px solid #d0d7de;
                border-radius: 6px;
                padding: 6px;
                font-family: Consolas, 'Malgun Gothic', monospace;
                font-size: 12px;
                color: #1f2328;
            }
            QHeaderView::section {
                background-color: #f0f3f6;
                padding: 6px;
                border: none;
                border-bottom: 1px solid #d0d7de;
                font-weight: 600;
            }
            QPushButton {
                padding: 7px 14px;
                border: 1px solid #d0d7de;
                border-radius: 6px;
                background-color: #ffffff;
                font-weight: 600;
            }
            QPushButton:hover:enabled {
                background-color: #f3f4f6;
            }
            QPushButton:disabled {
                color: #8c959f;
                background-color: #f6f8fa;
            }
            QPushButton#primaryBtn {
                background-color: #0969da;
                color: #ffffff;
                border-color: #0969da;
            }
            QPushButton#primaryBtn:hover:enabled {
                background-color: #0858b9;
            }
            QPushButton#accentBtn {
                background-color: #1a7f37;
                color: #ffffff;
                border-color: #1a7f37;
            }
            QPushButton#accentBtn:hover:enabled {
                background-color: #15692d;
            }
            QPushButton#dangerBtn {
                color: #cf222e;
                border-color: #cf222e;
                background-color: #ffffff;
            }
            QPushButton#dangerBtn:hover:enabled {
                background-color: #ffebe9;
            }
            """
        )

    def _set_busy(self, busy: bool) -> None:
        self.analyze_btn.setEnabled(not busy)
        self.clear_page_btn.setEnabled(not busy)
        self.api_key_btn.setEnabled(not busy)
        self.search_btn.setEnabled(not busy)
        self.clear_search_btn.setEnabled(not busy)
        self.deep_crawl_btn.setEnabled(not busy)
        self.search_input.setEnabled(not busy)
        self.model_combo.setEnabled(not busy)
        self.url_input.setEnabled(not busy)
        self.scroll_spin.setEnabled(not busy)
        self.show_browser_checkbox.setEnabled(not busy)
        self.scrape_btn.setEnabled((not busy) and self.fields_table.rowCount() > 0)
        self.select_all_btn.setEnabled(not busy)
        self.deselect_all_btn.setEnabled(not busy)
        has_results = len(self._scraped_rows) > 0
        self.export_csv_btn.setEnabled((not busy) and has_results)
        self.export_excel_btn.setEnabled((not busy) and has_results)

    def _refresh_api_key_button(self) -> None:
        has_key = bool(get_gemini_api_key())
        if has_key:
            self.api_key_btn.setText("API Key 설정됨")
            self.api_key_btn.setToolTip("무료 Gemini API Key가 설정되어 있습니다. 클릭하여 변경/삭제할 수 있습니다.")
        else:
            self.api_key_btn.setText("API Key 입력")
            self.api_key_btn.setToolTip("무료 Gemini API Key가 설정되지 않았습니다. 클릭하여 키를 입력·저장하세요.")

    def _on_api_key_clicked(self) -> None:
        dlg = ApiKeyDialog(current_key=get_gemini_api_key(), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._refresh_api_key_button()
            has_key = bool(get_gemini_api_key())
            self.status_label.setText(
                "Gemini API Key가 .env에 저장되었습니다." if has_key else "Gemini API Key가 삭제되었습니다."
            )

    def _on_clear_search_clicked(self) -> None:
        self.search_input.clear()
        if self.url_input.text().strip():
            self._on_analyze_clicked()

    def _on_clear_page_clicked(self) -> None:
        """현재 웹페이지 URL 및 분석/수집 상태를 모두 초기화합니다."""
        self.url_input.clear()
        self.search_input.clear()
        self.result_filter_input.clear()

        self._raw_html = ""
        self._analyzed_url = ""
        self._analyzed_scroll_count = -1
        self._container_selector = ""
        self._scraped_rows = []

        self.fields_table.setRowCount(0)
        self.result_table.clear()
        self.result_table.setRowCount(0)
        self.result_table.setColumnCount(0)

        self.item_count_label.setText("감지된 아이템: 0개")
        self.result_count_label.setText("수집 건수: 0건")
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText("분석 대기 중...")

        self._set_busy(False)
        self.url_input.setFocus()

    def _append_log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{timestamp}] {message}")
        scrollbar = self.log_view.verticalScrollBar()
        if scrollbar is not None:
            scrollbar.setValue(scrollbar.maximum())

    def _on_clear_log_clicked(self) -> None:
        self.log_view.clear()

    def _on_analyze_clicked(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "입력 오류", "분석할 웹사이트 URL을 입력해 주세요.")
            return
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
            self.url_input.setText(url)

        self._set_busy(True)
        self.progress_bar.setRange(0, 0)  # 무한 진행 표시
        search_query = self.search_input.text().strip()
        self.status_label.setText(
            f"'{search_query}' 항목 검색 분석 시작..." if search_query else "웹페이지 분석 시작..."
        )

        headless = not self.show_browser_checkbox.isChecked()
        scroll_count = self.scroll_spin.value()
        cached_html = (
            self._raw_html
            if (self._raw_html and self._analyzed_url == url and self._analyzed_scroll_count == scroll_count)
            else ""
        )

        selected_model = self.model_combo.currentData() or DEFAULT_MODEL
        self._analyze_worker = AnalyzeWorker(
            url=url,
            headless=headless,
            scroll_count=scroll_count,
            search_query=search_query,
            cached_raw_html=cached_html,
            model_name=selected_model,
            parent=self,
        )
        self._analyze_worker.status_signal.connect(self.status_label.setText)
        self._analyze_worker.finished_signal.connect(self._on_analyze_finished)
        self._analyze_worker.error_signal.connect(self._on_worker_error)
        self._analyze_worker.start()

    def _on_analyze_finished(self, result: dict) -> None:
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)

        self._raw_html = result.get("raw_html", "")
        self._analyzed_url = result.get("url", self.url_input.text().strip())
        self._analyzed_scroll_count = self.scroll_spin.value()
        self._container_selector = result.get("container_selector", "")
        item_count = result.get("item_count", 0)
        fields = result.get("fields", [])
        mode = result.get("mode", "gemini")
        warning = result.get("warning")
        search_query = result.get("search_query", "")

        self.item_count_label.setText(f"감지된 아이템: {item_count}개")
        self._populate_fields_table(fields)
        self._set_busy(False)

        mode_text = "Gemini AI" if mode == "gemini" else "로컬 휴리스틱"
        model_used = result.get("model_used", "")
        engine_badge = f"{mode_text} · {model_used}" if (mode == "gemini" and model_used) else mode_text
        query_prefix = f"['{search_query}' 검색] " if search_query else ""
        if warning:
            short_warning = warning.splitlines()[0]
            if len(short_warning) > 80:
                short_warning = short_warning[:77] + "..."
            self.status_label.setText(f"{query_prefix}[{engine_badge}] 분석 완료 ({len(fields)}개 항목) - {short_warning}")
            self.status_label.setToolTip(warning)
            QMessageBox.information(self, "분석 안내", warning)
        else:
            self.status_label.setToolTip("")
            self.status_label.setText(
                f"{query_prefix}[{engine_badge}] 구조 분석 완료: {item_count}개 아이템, {len(fields)}개 항목 감지"
            )

        self._append_log(
            f"[구조 분석 완료] URL: {self._analyzed_url} | 엔진: {engine_badge} | "
            f"컨테이너: {self._container_selector or '-'} ({item_count}개 아이템)"
        )
        hierarchy = result.get("hierarchy") or ("미분류", "", "")
        sub_link_count = result.get("sub_link_count", 0)
        structure_type = result.get("structure_type", "single")
        hier_text = " > ".join(p for p in hierarchy if p and p != "미분류") or "미분류"
        if structure_type == "multi":
            self._append_log(
                f"  - [계층 구조 판별] 복합 계층 (경로: {hier_text} | 서브링크 {sub_link_count}개 감지 → '카테고리→서브 크롤링' 또는 현재 페이지 크롤링 가능)"
            )
        else:
            self._append_log(
                f"  - [계층 구조 판별] 단일 계층 (경로: {hier_text} → '2. 선택 항목 크롤링 실행'으로 바로 수집 가능)"
            )
        for field in fields:
            f_name = str(field.get("field_name", "")).strip() or "항목"
            t_name = str(field.get("tag_name", "")).strip()
            sel = str(field.get("selector", "")).strip() or "(컨테이너 자체)"
            attr = str(field.get("attr", "text")).strip() or "text"
            tag_prefix = f"<{t_name}> " if t_name else ""
            self._append_log(f"  - 감지 태그 [{f_name}]: {tag_prefix}{sel} [{attr}]")

    def _populate_fields_table(self, fields: list[dict]) -> None:
        self.fields_table.setRowCount(0)
        for field in fields:
            row_idx = self.fields_table.rowCount()
            self.fields_table.insertRow(row_idx)

            chk_item = QTableWidgetItem()
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Checked)
            chk_item.setData(
                Qt.ItemDataRole.UserRole,
                {
                    "tag_name": field.get("tag_name", ""),
                    "selector": field.get("selector", ""),
                    "attr": field.get("attr", "text"),
                },
            )
            self.fields_table.setItem(row_idx, 0, chk_item)

            name_item = QTableWidgetItem(str(field.get("field_name", "")))
            name_item.setFlags(Qt.ItemFlag.ItemIsEditable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.fields_table.setItem(row_idx, 1, name_item)

            tag_name = str(field.get("tag_name", "")).strip()
            selector = str(field.get("selector", "")).strip()
            attr = str(field.get("attr", "text")).strip()
            tag_prefix = f"<{tag_name}> " if tag_name else ""
            sel_display = selector if selector else "(컨테이너 자체)"
            tag_display = f"{tag_prefix}{sel_display} [{attr}]"
            tag_item = QTableWidgetItem(tag_display)
            tag_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            tag_item.setToolTip(f"태그: <{tag_name or '-'}>\n셀렉터: {sel_display}\n추출 속성: {attr}")
            self.fields_table.setItem(row_idx, 2, tag_item)

            sample_item = QTableWidgetItem(str(field.get("sample_value", "")))
            sample_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.fields_table.setItem(row_idx, 3, sample_item)

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self.fields_table.rowCount()):
            item = self.fields_table.item(row, 0)
            if item is not None:
                item.setCheckState(state)

    def _get_selected_fields(self) -> list[dict]:
        selected: list[dict] = []
        for row in range(self.fields_table.rowCount()):
            chk_item = self.fields_table.item(row, 0)
            name_item = self.fields_table.item(row, 1)
            if chk_item is None or chk_item.checkState() != Qt.CheckState.Checked:
                continue

            meta = chk_item.data(Qt.ItemDataRole.UserRole) or {}
            field_name = (name_item.text().strip() if name_item else "") or f"항목_{row + 1}"
            selected.append(
                {
                    "field_name": field_name,
                    "tag_name": meta.get("tag_name", ""),
                    "selector": meta.get("selector", ""),
                    "attr": meta.get("attr", "text"),
                }
            )
        return selected

    def _on_scrape_clicked(self) -> None:
        selected_fields = self._get_selected_fields()
        if not selected_fields:
            QMessageBox.warning(self, "선택 오류", "크롤링할 항목을 최소 1개 이상 선택해 주세요.")
            return
        if not self._container_selector:
            QMessageBox.warning(self, "분석 필요", "먼저 웹페이지 구조 분석을 실행해 주세요.")
            return

        self._set_busy(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText("선택 항목 데이터 수집 중...")

        self._scrape_worker = ScrapeWorker(
            url=self._analyzed_url or self.url_input.text().strip(),
            container_selector=self._container_selector,
            selected_fields=selected_fields,
            raw_html=self._raw_html,
            headless=not self.show_browser_checkbox.isChecked(),
            scroll_count=self.scroll_spin.value(),
            parent=self,
        )
        self._scrape_worker.progress_signal.connect(self.progress_bar.setValue)
        self._scrape_worker.log_signal.connect(self._append_log)
        self._scrape_worker.finished_signal.connect(self._on_scrape_finished)
        self._scrape_worker.error_signal.connect(self._on_worker_error)
        self._scrape_worker.start()

    def _on_scrape_finished(self, rows: list) -> None:
        self._scraped_rows = rows
        self._populate_result_table(rows)
        self._filter_result_table(self.result_filter_input.text())
        self.progress_bar.setValue(100)
        self.status_label.setText(f"총 {len(rows)}건 수집 완료")
        self._set_busy(False)

    def _on_deep_crawl_clicked(self) -> None:
        dlg = DeepCrawlDialog(
            initial_url=self.url_input.text().strip(),
            initial_query=self.search_input.text().strip() or "별점+리뷰",
            scroll_count=self.scroll_spin.value(),
            show_browser=self.show_browser_checkbox.isChecked(),
            parent=self,
        )
        if not dlg.exec():
            return

        cfg = dlg.get_config()
        self._set_busy(True)
        self.stop_deep_btn.setVisible(True)
        self.stop_deep_btn.setEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setToolTip("")
        self.status_label.setText("카테고리 → 서브페이지 심층 크롤링 시작...")

        selected_model = self.model_combo.currentData() or DEFAULT_MODEL
        self._deep_worker = DeepCrawlWorker(
            categories=cfg["categories"],
            sub_query=cfg["sub_query"],
            max_items_per_category=cfg["max_items"],
            headless=cfg["headless"],
            scroll_count=cfg["scroll_count"],
            model_name=selected_model,
            parent=self,
        )
        self._deep_worker.status_signal.connect(self.status_label.setText)
        self._deep_worker.progress_signal.connect(self.progress_bar.setValue)
        self._deep_worker.log_signal.connect(self._append_log)
        self._deep_worker.finished_signal.connect(self._on_deep_crawl_finished)
        self._deep_worker.error_signal.connect(self._on_worker_error)
        self._deep_worker.start()

    def _on_stop_deep_clicked(self) -> None:
        if self._deep_worker and self._deep_worker.isRunning():
            self._deep_worker.requestInterruption()
            self.stop_deep_btn.setEnabled(False)
            self.status_label.setText("현재 페이지 처리 후 수집을 중단합니다...")

    def _on_deep_crawl_finished(self, payload: dict) -> None:
        self.stop_deep_btn.setVisible(False)
        rows = payload.get("rows", [])
        total_cats = payload.get("total_categories", 0)
        interrupted = payload.get("interrupted", False)

        self._scraped_rows = rows
        self._populate_result_table(rows)
        self._filter_result_table(self.result_filter_input.text())
        if not interrupted:
            self.progress_bar.setValue(100)
            self.status_label.setText(f"심층 크롤링 완료: {total_cats}개 카테고리에서 총 {len(rows)}건 수집")
        else:
            self.status_label.setText(f"수집 중단됨: 현재까지 총 {len(rows)}건 확보")
        self._set_busy(False)

    def _filter_result_table(self, query: str) -> None:
        keyword = (query or "").strip().lower()
        total = self.result_table.rowCount()
        visible_count = 0
        for r_idx in range(total):
            if not keyword:
                self.result_table.setRowHidden(r_idx, False)
                visible_count += 1
                continue
            matched = False
            for c_idx in range(self.result_table.columnCount()):
                item = self.result_table.item(r_idx, c_idx)
                if item and keyword in item.text().lower():
                    matched = True
                    break
            self.result_table.setRowHidden(r_idx, not matched)
            if matched:
                visible_count += 1

        if keyword and total > 0:
            self.result_count_label.setText(f"수집 건수: {visible_count}/{total}건")
        else:
            self.result_count_label.setText(f"수집 건수: {total}건")

    def _populate_result_table(self, rows: list[dict[str, str]]) -> None:
        self.result_table.clear()
        if not rows:
            self.result_table.setRowCount(0)
            self.result_table.setColumnCount(0)
            return

        headers = list(rows[0].keys())
        self.result_table.setColumnCount(len(headers))
        self.result_table.setHorizontalHeaderLabels(headers)
        self.result_table.setRowCount(len(rows))

        for r_idx, row_data in enumerate(rows):
            for c_idx, col_name in enumerate(headers):
                val = str(row_data.get(col_name, ""))
                self.result_table.setItem(r_idx, c_idx, QTableWidgetItem(val))

        self.result_table.resizeColumnsToContents()
        for c_idx in range(len(headers)):
            if self.result_table.columnWidth(c_idx) > 360:
                self.result_table.setColumnWidth(c_idx, 360)

    def _on_worker_error(self, message: str) -> None:
        self.stop_deep_btn.setVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText("오류 발생")
        self._append_log(f"[오류] {message}")
        self._set_busy(False)
        QMessageBox.critical(self, "작업 오류", message)

    def _on_export_csv(self) -> None:
        if not self._scraped_rows:
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "CSV 파일 저장",
            "crawled_data.csv",
            "CSV Files (*.csv)",
        )
        if not file_path:
            return
        try:
            df = pd.DataFrame(self._scraped_rows)
            df.to_csv(file_path, index=False, encoding="utf-8-sig")
            self.status_label.setText(f"CSV 저장 완료: {file_path}")
            QMessageBox.information(self, "저장 완료", f"CSV 파일이 저장되었습니다.\n{file_path}")
        except Exception as exc:
            QMessageBox.critical(self, "저장 오류", f"CSV 저장 중 오류가 발생했습니다:\n{exc}")

    def _on_export_excel(self) -> None:
        if not self._scraped_rows:
            return
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Excel 파일 저장",
            "crawled_data.xlsx",
            "Excel Files (*.xlsx)",
        )
        if not file_path:
            return
        try:
            df = pd.DataFrame(self._scraped_rows)
            df.to_excel(file_path, index=False, engine="openpyxl")
            self.status_label.setText(f"Excel 저장 완료: {file_path}")
            QMessageBox.information(self, "저장 완료", f"Excel 파일이 저장되었습니다.\n{file_path}")
        except Exception as exc:
            QMessageBox.critical(self, "저장 오류", f"Excel 저장 중 오류가 발생했습니다:\n{exc}")
