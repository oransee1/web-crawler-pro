"""애플리케이션 환경변수(.env) 및 Gemini API Key 관리 모듈."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv, set_key, unset_key

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def get_gemini_api_key() -> str:
    """`.env` 및 프로세스 환경변수에서 GEMINI_API_KEY를 로드해 반환합니다."""
    if ENV_PATH.exists():
        load_dotenv(dotenv_path=ENV_PATH, override=True)
    return os.getenv("GEMINI_API_KEY", "").strip()


def save_gemini_api_key(api_key: str) -> Path:
    """GEMINI_API_KEY를 `.env` 파일에 저장하고 현재 프로세스 환경변수에 즉시 반영합니다.

    빈 문자열이 전달되면 `.env`와 환경변수에서 키를 제거합니다.
    """
    cleaned = (api_key or "").strip()
    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not ENV_PATH.exists():
        ENV_PATH.touch()

    if cleaned:
        set_key(str(ENV_PATH), "GEMINI_API_KEY", cleaned, quote_mode="never")
        os.environ["GEMINI_API_KEY"] = cleaned
    else:
        unset_key(str(ENV_PATH), "GEMINI_API_KEY")
        os.environ.pop("GEMINI_API_KEY", None)

    return ENV_PATH
