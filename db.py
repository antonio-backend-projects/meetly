import os
import json
import pymysql
import redis
from contextlib import contextmanager
from dotenv import load_dotenv

load_dotenv()

_redis = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)

def get_redis():
    return _redis

def _db_conn():
    return pymysql.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "3306")),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", ""),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
        charset="utf8mb4"
    )

@contextmanager
def db_conn():
    conn = _db_conn()
    try:
        yield conn
    finally:
        conn.close()

def save_state(user_id: str, state: dict, ttl_sec: int = 7200):
    r = get_redis()
    r.setex(f"conv:{user_id}", ttl_sec, json.dumps(state, ensure_ascii=False))

def load_state(user_id: str) -> dict | None:
    r = get_redis()
    raw = r.get(f"conv:{user_id}")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        return None