"""실행: .venv/Scripts/python -m unittest  (임시 폴더만 사용하고 실제 기록은 건드리지 않음)"""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.assertEqual(got["searches"], ["고유치"])
        self.assertEqual([p["node_id"] for p in got["viewed_papers"]], ["NODE111"])
        self.assertNotIn("warnings", got)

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
        self.assertEqual(got["unread"], ["NODE333"])
        self.assertEqual(sum(got["excluded"].values()), 4)

    def test_every_start_requests_new_papers(self):
        paper = {"title": "새 논문", "url": DETAIL + "NODE333"}
        pick = {"node_id": "NODE333", "reason": "비슷한 주제"}
        # 후보로 저장되지 않은 논문은 추천할 수 없다.
        self.assertEqual(store.save_recommendations([pick]), {"saved": [], "not_saved": ["NODE333"]})
        store.filter_unread([paper])
        self.assertEqual(store.save_recommendations([pick]), {"saved": [paper]})
        self.assertIn("hookSpecificOutput", session_start.build())
        # 이미 추천한 논문은 다시 나오지 않는다.
        self.assertEqual(store.filter_unread([paper])["unread"], [])
        self.assertEqual(store.save_recommendations([pick])["saved"], [])

    def test_leftover_candidates_are_reused(self):
        store.filter_unread([
            {"title": f"후보 {n}", "url": DETAIL + f"NODE{n}"} for n in (331, 332, 333, 334)
        ])
        store.save_recommendations([{"node_id": "NODE331", "reason": "추천"}])
        store.mark_paper("NODE332", "read")
        with store.connect() as con:
            con.execute("UPDATE candidates SET day = '2000-01-01' WHERE node_id = 'NODE333'")
        # 추천함, 읽음, 기한 지남을 빼고 하나만 남는다.
        self.assertEqual(
            store.get_interests()["candidates"], [{"node_id": "NODE334", "title": "후보 334"}]
        )

    def test_keywords_work_without_history(self):
        self.history.unlink()
        self.assertIn("warnings", store.get_interests())
        store.update_keywords(add=["  토픽  모델링 ", "LDA", "lda", " "])
        got = store.get_interests(limit=1)
        self.assertEqual(got["keywords"], ["토픽 모델링", "LDA"])
        self.assertNotIn("viewed_papers", got)
        self.assertNotIn("warnings", got)
        self.assertEqual(store.update_keywords(remove=["lda"]), {"keywords": ["토픽 모델링"]})

    def test_history_can_be_turned_off(self):
        with mock.patch.object(store, "USE_HISTORY", False), \
                mock.patch.object(store, "read_history") as read:
            self.assertEqual(store.get_interests(), {})
            store.filter_unread([{"title": "새 논문", "url": DETAIL + "NODE333"}])
            read.assert_not_called()

    def test_default_paths(self):
        home = Path("/home/me")
        data, browsers = store.default_paths("win32", {"LOCALAPPDATA": "/local"}, home)
        self.assertEqual(data, Path("/local/dbpia-mcp"))
        self.assertEqual(browsers[0], Path("/local/Google/Chrome/User Data"))
        data, browsers = store.default_paths("darwin", {}, home)
        self.assertEqual(data, home / "Library/Application Support/dbpia-mcp")
        self.assertIn(home / "Library/Application Support/Microsoft Edge", browsers)
        data, browsers = store.default_paths("linux", {}, home)
        self.assertEqual(data, home / ".local/share/dbpia-mcp")
        self.assertIn(home / ".config/google-chrome", browsers)

    def test_mark(self):
        store.mark_paper(DETAIL + "NODE555", "not_interested")
        got = store.filter_unread([{"title": "표시함", "url": DETAIL + "NODE555"}])
        self.assertEqual(got["unread"], [])
        with self.assertRaises(ValueError):
            store.mark_paper("엉뚱한 값", "read")


if __name__ == "__main__":
    unittest.main()
