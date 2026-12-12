"""Neon PostgreSQL(categories, products, reviews) 데이터 정제 및 적재 모듈."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS categories (
    id SERIAL PRIMARY KEY,
    major_category TEXT NOT NULL DEFAULT '미분류',
    mid_category TEXT NOT NULL DEFAULT '',
    sub_category TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (major_category, mid_category, sub_category)
);

CREATE TABLE IF NOT EXISTS products (
    id SERIAL PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    product_name TEXT NOT NULL DEFAULT '',
    product_url TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, product_name, product_url)
);

CREATE TABLE IF NOT EXISTS reviews (
    id SERIAL PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
    rating SMALLINT CHECK (rating BETWEEN 1 AND 5),
    review_text TEXT NOT NULL,
    review_hash TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


def get_database_url(dsn: str = "") -> str:
    """인자 또는 .env(DATABASE_URL / NEON_DATABASE_URL)에서 PostgreSQL DSN을 로드합니다."""
    if dsn and dsn.strip():
        return dsn.strip()
    load_dotenv(override=False)
    return (
        os.getenv("DATABASE_URL")
        or os.getenv("NEON_DATABASE_URL")
        or ""
    ).strip()


def clean_review_text(text: Any) -> str:
    """리뷰 본문의 개행 및 연속 공백을 단일 공백으로 정제합니다."""
    if text is None:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def parse_rating_int(raw_rating: Any) -> int | None:
    """별점 값을 1~5 정수형으로 변환합니다. 유효 범위 밖이거나 파싱 불가 시 None을 반환합니다."""
    if raw_rating is None:
        return None
    txt = str(raw_rating).strip()
    if not txt:
        return None
    match = re.search(r"\d+(?:\.\d+)?", txt)
    if not match:
        return None
    try:
        val = int(round(float(match.group(0))))
    except ValueError:
        return None
    if 1 <= val <= 5:
        return val
    return None


def normalize_row_for_db(row: dict[str, Any]) -> dict[str, Any]:
    """크롤링된 1개 행을 DB 적재용 표준 딕셔너리로 정제합니다."""
    major = str(row.get("대분류") or "").strip() or "미분류"
    mid = str(row.get("중분류") or "").strip()
    sub = str(row.get("소분류") or "").strip()
    product_name = str(row.get("상품명") or "").strip()
    product_url = str(row.get("상품URL") or "").strip()
    rating = parse_rating_int(row.get("별점"))
    review_text = clean_review_text(row.get("리뷰내용"))

    hash_src = f"{major}|{mid}|{sub}|{product_url}|{rating}|{review_text}"
    review_hash = hashlib.sha256(hash_src.encode("utf-8")).hexdigest()

    return {
        "major_category": major,
        "mid_category": mid,
        "sub_category": sub,
        "product_name": product_name,
        "product_url": product_url,
        "rating": rating,
        "review_text": review_text,
        "review_hash": review_hash,
    }


def _connect_postgres(dsn: str):
    """psycopg(v3) 또는 psycopg2를 사용해 PostgreSQL 연결을 생성합니다."""
    try:
        import psycopg  # type: ignore

        return psycopg.connect(dsn)
    except ImportError:
        pass

    try:
        import psycopg2  # type: ignore

        return psycopg2.connect(dsn)
    except ImportError as exc:
        raise RuntimeError(
            "PostgreSQL 적재를 위해 'psycopg[binary]' 또는 'psycopg2-binary' 패키지가 필요합니다."
        ) from exc


def ensure_schema(conn) -> None:
    """categories, products, reviews 테이블이 없으면 생성합니다."""
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def load_rows_to_postgres(rows: list[dict[str, Any]], dsn: str = "") -> dict[str, int]:
    """수집된 딕셔너리 리스트를 Neon PostgreSQL에 중복 없이 적재합니다."""
    resolved_dsn = get_database_url(dsn)
    if not resolved_dsn:
        raise ValueError("DATABASE_URL 또는 NEON_DATABASE_URL이 설정되어 있지 않습니다.")

    inserted_reviews = 0
    skipped_empty = 0

    conn = _connect_postgres(resolved_dsn)
    try:
        ensure_schema(conn)
        with conn.cursor() as cur:
            for raw_row in rows:
                norm = normalize_row_for_db(raw_row)
                if not norm["review_text"]:
                    skipped_empty += 1
                    continue

                cur.execute(
                    """
                    INSERT INTO categories (major_category, mid_category, sub_category)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (major_category, mid_category, sub_category) DO NOTHING
                    """,
                    (norm["major_category"], norm["mid_category"], norm["sub_category"]),
                )
                cur.execute(
                    """
                    SELECT id FROM categories
                    WHERE major_category = %s AND mid_category = %s AND sub_category = %s
                    """,
                    (norm["major_category"], norm["mid_category"], norm["sub_category"]),
                )
                category_id = cur.fetchone()[0]

                product_id = None
                if norm["product_name"] or norm["product_url"]:
                    cur.execute(
                        """
                        INSERT INTO products (category_id, product_name, product_url)
                        VALUES (%s, %s, %s)
                        ON CONFLICT (category_id, product_name, product_url) DO NOTHING
                        """,
                        (category_id, norm["product_name"], norm["product_url"]),
                    )
                    cur.execute(
                        """
                        SELECT id FROM products
                        WHERE category_id = %s AND product_name = %s AND product_url = %s
                        """,
                        (category_id, norm["product_name"], norm["product_url"]),
                    )
                    product_id = cur.fetchone()[0]

                cur.execute(
                    """
                    INSERT INTO reviews (category_id, product_id, rating, review_text, review_hash)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (review_hash) DO NOTHING
                    """,
                    (
                        category_id,
                        product_id,
                        norm["rating"],
                        norm["review_text"],
                        norm["review_hash"],
                    ),
                )
                if cur.rowcount and cur.rowcount > 0:
                    inserted_reviews += 1
        conn.commit()
    finally:
        conn.close()

    return {
        "total_rows": len(rows),
        "inserted_reviews": inserted_reviews,
        "skipped_empty": skipped_empty,
    }


def load_csv_to_postgres(csv_path: str | Path, dsn: str = "") -> dict[str, int]:
    """저장된 UTF-8-SIG CSV 파일을 읽어 Neon PostgreSQL에 적재합니다."""
    df = pd.read_csv(csv_path, encoding="utf-8-sig").fillna("")
    return load_rows_to_postgres(df.to_dict(orient="records"), dsn=dsn)


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("사용법: python -m core.db_loader <csv_파일_경로>")
        raise SystemExit(1)
    stats = load_csv_to_postgres(sys.argv[1])
    print(f"DB 적재 완료: {stats}")
