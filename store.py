"""DBpia 방문 기록 읽기와 추천 이력 저장. 표준 라이브러리만 사용한다."""
import os
import re
import sqlite3
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit


def default_paths(platform, env, home):
    """운영체제별 기본 (데이터 폴더, 브라우저 프로필 상위 폴더 목록)."""
    if platform == "win32":
        base = Path(env.get("LOCALAPPDATA") or home / "AppData/Local")
        data, browsers = base, ["Google/Chrome/User Data", "Microsoft/Edge/User Data"]
    elif platform == "darwin":
        base = home / "Library/Application Support"
        data, browsers = base, ["Google/Chrome", "Microsoft Edge"]
    else:
        base = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
        data = Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        browsers = ["google-chrome", "chromium", "microsoft-edge"]
    return data / "dbpia-mcp", [base / b for b in browsers]


_data, _browsers = default_paths(sys.platform, os.environ, Path.home())
DATA_DIR = Path(os.environ.get("DBPIA_MCP_DATA") or _data)
BROWSER_ROOTS = [
    Path(p) for p in os.environ.get("DBPIA_MCP_BROWSERS", "").split(os.pathsep) if p
] or _browsers
# 끄면 브라우저 기록을 읽지 않는다. 이미 모아 둔 기록은 그대로 쓴다.
USE_HISTORY = os.environ.get("DBPIA_MCP_HISTORY", "on").strip().lower() not in (
    "off", "0", "false", "no")
STATUSES = ("read", "not_interested")
CANDIDATE_DAYS = 14  # 남은 후보를 재사용하는 기간

# 다른 사이트의 기록은 가져오지 않도록 SQL 단계에서 DBpia 주소만 고른다.
HISTORY_SQL = """
SELECT url, title, visit_count, last_visit_time FROM urls
WHERE url LIKE 'https://dbpia.co.kr/%' OR url LIKE 'https://%.dbpia.co.kr/%'
   OR url LIKE 'http://dbpia.co.kr/%'  OR url LIKE 'http://%.dbpia.co.kr/%'
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    node_id TEXT PRIMARY KEY, title TEXT, visits INTEGER, last_seen TEXT);
CREATE TABLE IF NOT EXISTS searches (
    query TEXT PRIMARY KEY, visits INTEGER, last_seen TEXT);
CREATE TABLE IF NOT EXISTS recommendations (
    node_id TEXT PRIMARY KEY, title TEXT, url TEXT, reason TEXT, day TEXT);
CREATE TABLE IF NOT EXISTS marks (
    node_id TEXT PRIMARY KEY, title TEXT, status TEXT, marked_at TEXT);
CREATE TABLE IF NOT EXISTS candidates (
    node_id TEXT PRIMARY KEY, title TEXT, url TEXT, day TEXT);
CREATE TABLE IF NOT EXISTS keywords (
    keyword TEXT PRIMARY KEY COLLATE NOCASE, added_at TEXT);
"""


@contextmanager
def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA_DIR / "dbpia.db", timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def is_dbpia(url):
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host == "dbpia.co.kr" or host.endswith(".dbpia.co.kr")


def node_id_of(url):
    """DBpia 논문 상세 주소면 nodeId, 아니면 None."""
    if not is_dbpia(url):
        return None
    parts = urlsplit(url)
    if not re.fullmatch(r"/journal/(articleDetail|detail)/?", parts.path, re.I):
        return None
    params = {k.lower(): v[0] for k, v in parse_qs(parts.query).items()}
    node = params.get("nodeid", "").strip().upper()
    return node if re.fullmatch(r"[A-Z]+\d+", node) else None


def query_of(url):
    """DBpia 검색 결과 주소면 검색어, 아니면 None."""
    parts = urlsplit(url)
    if not is_dbpia(url) or not parts.path.lower().startswith("/search"):
        return None
    params = parse_qs(parts.query)
    for key in ("query", "searchAll", "keyword"):
        if params.get(key):
            return " ".join(params[key][0].split()) or None
    return None


def clean_title(title):
    title = re.sub(r"\s*[-|:]\s*DBpia\s*$", "", title or "", flags=re.I)
    return re.sub(r"\s*[-|:]?\s*논문\s*$", "", title).strip()


def title_key(title):
    return re.sub(r"[\W_]+", "", clean_title(title)).lower()


def chrome_time(value):
    moment = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=value or 0)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def read_history(path):
    # immutable: 브라우저가 켜져 있어도 원본을 잠그거나 바꾸지 않고 읽는다.
    uri = f"file:{quote(path.as_posix())}?mode=ro&immutable=1"
    con = sqlite3.connect(uri, uri=True)
    try:
        return con.execute(HISTORY_SQL).fetchall()
    finally:
        con.close()


def sync_history():
    """새 DBpia 기록을 자체 DB에 누적한다. 읽지 못한 프로필은 경고로 돌려준다."""
    if not USE_HISTORY:
        return []
    warnings, rows = [], []
    files = [f for root in BROWSER_ROOTS for f in sorted(root.glob("*/History"))]
    for path in files:
        try:
            rows += read_history(path)
        except sqlite3.Error as error:
            warnings.append(f"{path.parent.name} 프로필을 읽지 못했습니다: {error}")
    upsert = """
        INSERT INTO {table} VALUES ({marks}) ON CONFLICT DO UPDATE SET
        visits = max(visits, excluded.visits), last_seen = max(last_seen, excluded.last_seen)
    """
    with connect() as con:
        # 키워드만으로도 추천할 수 있으므로, 키워드가 있으면 기록이 없어도 알리지 않는다.
        if not files and not _keywords(con):
            warnings.append("Chrome/Edge 방문 기록 파일을 찾지 못했습니다.")
        for url, title, visits, seen in rows:
            seen = chrome_time(seen)
            if node := node_id_of(url):
                con.execute(
                    upsert.format(table="papers", marks="?,?,?,?"),
                    (node, clean_title(title), visits, seen),
                )
            elif query := query_of(url):
                con.execute(
                    upsert.format(table="searches", marks="?,?,?"), (query, visits, seen)
                )
    return warnings


def _saved_candidates(con):
    """기한이 지났거나 그 사이 읽은 후보를 지우고, 남은 후보를 최신순으로 돌려준다."""
    oldest = (date.today() - timedelta(days=CANDIDATE_DAYS)).isoformat()
    con.execute("DELETE FROM candidates WHERE day < ?", (oldest,))
    rows = con.execute("SELECT node_id, title, url FROM candidates ORDER BY day DESC, rowid")
    rows = [dict(r) for r in rows]
    unread, _ = _split_unread(con, rows)
    keep = {p["node_id"] for p in unread}
    con.executemany(
        "DELETE FROM candidates WHERE node_id = ?",
        [(r["node_id"],) for r in rows if r["node_id"] not in keep],
    )
    return unread


def _keywords(con):
    return [r["keyword"] for r in con.execute("SELECT keyword FROM keywords ORDER BY rowid")]


def update_keywords(add=(), remove=()):
    """관심 키워드를 등록하거나 지우고, 현재 목록을 돌려준다."""
    def clean(words):
        return [w for w in (" ".join(word.split()) for word in words) if w]

    now = datetime.now().isoformat(timespec="seconds")
    with connect() as con:
        con.executemany("DELETE FROM keywords WHERE keyword = ?", [(w,) for w in clean(remove)])
        con.executemany(
            "INSERT OR IGNORE INTO keywords VALUES (?,?)", [(w, now) for w in clean(add)]
        )
        return {"keywords": _keywords(con)}


def get_interests(limit=10):
    warnings = sync_history()
    with connect() as con:
        def fetch(sql):
            return [dict(r) for r in con.execute(sql, (limit,))]

        result = {
            # 직접 등록한 키워드는 limit과 관계없이 모두 보낸다.
            "keywords": _keywords(con),
            "searches": [r["query"] for r in fetch(
                "SELECT query FROM searches ORDER BY last_seen DESC LIMIT ?"
            )],
            "viewed_papers": fetch(
                "SELECT node_id, title FROM papers ORDER BY last_seen DESC LIMIT ?"
            ),
            "not_interested": [r["title"] for r in fetch(
                "SELECT title FROM marks WHERE status = 'not_interested' AND title != '' "
                "ORDER BY marked_at DESC LIMIT ?"
            )],
            "candidates": [
                {"node_id": p["node_id"], "title": p["title"]}
                for p in _saved_candidates(con)[:limit]
            ],
        }
    # 대화에 남는 토큰을 줄이려고 빈 항목은 보내지 않는다.
    result["warnings"] = warnings
    return {k: v for k, v in result.items() if v}


def _split_unread(con, candidates):
    known = {}
    for table, reason in (
        ("recommendations", "이미 추천함"),
        ("papers", "이미 열어봄"),
        ("marks", "읽음/관심 없음 표시"),
    ):
        for row in con.execute(f"SELECT node_id, title FROM {table}"):
            known[row["node_id"]] = (title_key(row["title"]), reason)

    unread, excluded, seen = [], [], set()
    for item in candidates:
        node = node_id_of(item["url"])
        key = title_key(item["title"])
        reason = None
        if not node:
            reason = "DBpia 논문 상세 주소가 아님"
        elif node in seen:
            reason = "후보 중복"
        elif node in known:
            reason = known[node][1]
        elif len(key) >= 10:
            # 방문 기록 제목에는 저자·학회명이 뒤에 붙으므로 앞부분으로 비교한다.
            reason = next((why for old, why in known.values() if old.startswith(key)), None)
        if reason:
            excluded.append({"title": item["title"], "reason": reason})
        else:
            seen.add(node)
            unread.append({**item, "node_id": node})
    return unread, excluded


def filter_unread(candidates):
    """안 읽은 후보를 저장하고 node_id만 돌려준다. 제목과 주소는 호출한 쪽이 이미 안다."""
    warnings = sync_history()
    today = date.today().isoformat()
    with connect() as con:
        unread, excluded = _split_unread(con, candidates)
        con.executemany(
            "INSERT OR REPLACE INTO candidates VALUES (?,?,?,?)",
            [(p["node_id"], p["title"], p["url"], today) for p in unread],
        )
    result = {"unread": [p["node_id"] for p in unread]}
    if excluded:
        result["excluded"] = dict(Counter(e["reason"] for e in excluded))
    if warnings:
        result["warnings"] = warnings
    return result


def save_recommendations(papers):
    """저장된 후보를 node_id로 찾아 추천 이력으로 옮기고, 보여줄 제목과 주소를 돌려준다."""
    today = date.today().isoformat()
    saved, not_saved = [], []
    with connect() as con:
        for p in papers:
            node = p["node_id"].strip().upper()
            row = con.execute(
                "SELECT title, url FROM candidates WHERE node_id = ?", (node,)
            ).fetchone()
            if not row or not _split_unread(con, [dict(row)])[0]:
                not_saved.append(node)
                continue
            con.execute(
                "INSERT INTO recommendations VALUES (?,?,?,?,?)",
                (node, row["title"], row["url"], p["reason"], today),
            )
            con.execute("DELETE FROM candidates WHERE node_id = ?", (node,))
            saved.append(dict(row))
    return {"saved": saved, "not_saved": not_saved} if not_saved else {"saved": saved}


def mark_paper(paper, status):
    if status not in STATUSES:
        raise ValueError(f"status는 {STATUSES} 중 하나여야 합니다.")
    node = node_id_of(paper) or paper.strip().upper()
    if not re.fullmatch(r"[A-Z]+\d+", node):
        raise ValueError("DBpia 논문 주소나 nodeId(예: NODE02454872)를 넣어주세요.")
    with connect() as con:
        row = con.execute(
            "SELECT title FROM recommendations WHERE node_id = ? "
            "UNION ALL SELECT title FROM papers WHERE node_id = ?",
            (node, node),
        ).fetchone()
        title = row["title"] if row else ""
        con.execute(
            "INSERT OR REPLACE INTO marks VALUES (?,?,?,?)",
            (node, title, status, datetime.now().isoformat(timespec="seconds")),
        )
    return {"node_id": node, "title": title, "status": status}
