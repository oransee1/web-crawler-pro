"""Universal AI Web Crawler 애플리케이션 진입점."""

import ctypes
import sys
from pathlib import Path

from dotenv import load_dotenv
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from ui.main_window import MainWindow


def main() -> int:
    """애플리케이션을 초기화하고 메인 윈도우를 실행합니다."""
    load_dotenv()

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "oransee1.webcrawlerpro.app"
            )
        except Exception:
            pass

    app = QApplication(sys.argv)
    icon_path = Path(__file__).resolve().parent / "images" / "icon.png"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
