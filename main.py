"""Universal AI Web Crawler 애플리케이션 진입점."""

import sys

from dotenv import load_dotenv
from PyQt6.QtWidgets import QApplication

from ui.main_window import MainWindow


def main() -> int:
    """애플리케이션을 초기화하고 메인 윈도우를 실행합니다."""
    load_dotenv()
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
