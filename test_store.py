"""실행: .venv/Scripts/python -m unittest  (임시 폴더만 사용하고 실제 기록은 건드리지 않음)"""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

TMP = tempfile.TemporaryDirectory()
os.environ["DBPIA_MCP_DATA"] = str(Path(TMP.name) / "data")
os.environ["DBPIA_MCP_BROWSERS"] = str(Path(TMP.name) / "User Data")

import session_start  # noqa: E402
import store  # noqa: E402

DETAIL = "https://www.dbpia.co.kr/journal/articleDetail?nodeId="


class StoreTest(unittest.TestCase):
    def setUp(self):
        (store.DATA_DIR / "dbpia.db").unlink(missing_ok=True)
        profile = store.BROWSER_ROOTS[0] / "Default"
        profile.mkdir(parents=True, exist_ok=True)
        self.history = profile / "History"
        self.history.unlink(missing_ok=True)
        con = sqlite3.connect(self.history)
        con.execute("CREATE TABLE urls (url, title, visit_count, last_visit_time)")
        t = 13_400_000_000_000_000
        con.executemany(
            "INSERT INTO urls VALUES (?,?,?,?)",
            [
                (DETAIL + "NODE111", "부분구조법을 이용한 고유치 해석 - 한국학회 : 논문 - DBpia", 2, t),
                ("https://www.dbpia.co.kr/search/topSearch?query=%EA%B3%A0%EC%9C%A0%EC%B9%98", "x", 1, t),
                ("https://example.com/?next=https://www.dbpia.co.kr/", "비밀", 1, t),
                ("https://evil.com/a.dbpia.co.kr/search?query=secret", "비밀", 1, t),
            ],
        )
        con.commit()
        con.close()

    def test_only_dbpia_is_collected(self):
        got = store.get_interests()
        self.assertEqual([s["query"] for s in got["searches"]], ["고유치"])
        self.assertEqual([p["node_id"] for p in got["viewed_papers"]], ["NODE111"])
        self.assertEqual(got["warnings"], [])

    def test_history_survives_browser_deletion(self):
        store.sync_history()
        con = sqlite3.connect(self.history)
        con.execute("DELETE FROM urls")
        con.commit()
        con.close()
        self.assertEqual(len(store.get_interests()["viewed_papers"]), 1)

    def test_filter(self):
        got = store.filter_unread([
            {"title": "본 논문", "url": DETAIL + "NODE111&language=ko_KR"},
            {"title": "부분구조법을 이용한 고유치 해석", "url": DETAIL + "NODE222"},
            {"title": "새 논문", "url": DETAIL + "NODE333"},
            {"title": "새 논문", "url": DETAIL + "NODE333"},
            {"title": "가짜", "url": "https://dbpia.co.kr.evil.com/journal/detail?nodeId=NODE4"},
        ])
        self.assertEqual([p["node_id"] for p in got["unread"]], ["NODE333"])
        self.assertEqual(len(got["excluded"]), 4)

    def test_daily_flow(self):
        self.assertIn("hookSpecificOutput", session_start.build())
        paper = {"title": "새 논문", "url": DETAIL + "NODE333", "reason": "비슷한 주제"}
        self.assertEqual(store.save_recommendations([paper])["saved"], ["새 논문"])
        shown = session_start.build()
        self.assertNotIn("hookSpecificOutput", shown)
        self.assertIn("NODE333", shown["systemMessage"])
        self.assertEqual(store.save_recommendations([paper])["saved"], [])

    def test_empty_day_does_not_repeat(self):
        store.save_recommendations([])
        self.assertEqual(session_start.build(), {})

    def test_mark(self):
        store.mark_paper(DETAIL + "NODE555", "not_interested")
        got = store.filter_unread([{"title": "표시함", "url": DETAIL + "NODE555"}])
        self.assertEqual(got["unread"], [])
        with self.assertRaises(ValueError):
            store.mark_paper("엉뚱한 값", "read")


if __name__ == "__main__":
    unittest.main()
