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

    def test_missing_visit_time_does_not_crash(self):
        con = sqlite3.connect(self.history)
        con.executemany(
            "INSERT INTO urls VALUES (?,?,?,?)",
            [(DETAIL + "NODE112", "시각 0", 1, 0), (DETAIL + "NODE113", "시각 없음", 1, None)],
        )
        con.commit()
        con.close()
        got = [p["node_id"] for p in store.get_interests()["viewed_papers"]]
        # 시각을 모르는 논문도 수집하되 가장 오래된 것으로 취급한다.
        self.assertEqual(got[0], "NODE111")
        self.assertCountEqual(got, ["NODE111", "NODE112", "NODE113"])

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

    def test_similar_title_is_not_treated_as_read(self):
        # 읽은 논문 제목의 앞부분과 같을 뿐인 다른 논문은 남긴다.
        got = store.filter_unread([{"title": "부분구조법을 이용한 고유치", "url": DETAIL + "NODE222"}])
        self.assertEqual(got["unread"], ["NODE222"])

    def test_title_suffix_is_ignored(self):
        title = "부분구조법을 이용한 고유치 해석"
        for n, suffix in enumerate((
            " - 홍길동 | DBpia", " - 홍길동 | 서울대학교", " | 한국학회", " - 논문",
            " - 학회 논문집 - 한국학회 : 논문 - DBpia",
        )):
            with self.subTest(suffix):
                got = store.filter_unread([{"title": title + suffix, "url": DETAIL + f"NODE9{n}"}])
                self.assertEqual(got, {"unread": [], "excluded": {"이미 열어봄": 1}})

    def test_title_ending_with_paper_word_is_kept(self):
        self.assertEqual(store.clean_title("한국의 석사학위논문 - DBpia"), "한국의 석사학위논문")
        self.assertEqual(store.clean_title("고유치 해석 : 논문 - DBpia"), "고유치 해석")

    def test_same_title_in_one_batch(self):
        title = "같은 제목을 가진 충분히 긴 논문"
        got = store.filter_unread([
            {"title": title, "url": DETAIL + "NODE331"},
            {"title": title + " - 한국학회 : 논문 - DBpia", "url": DETAIL + "NODE332"},
            # 짧은 제목은 우연히 같을 수 있어 nodeId로만 구분한다.
            {"title": "서평", "url": DETAIL + "NODE333"},
            {"title": "서평", "url": DETAIL + "NODE334"},
        ])
        self.assertEqual(got, {"unread": ["NODE331", "NODE333", "NODE334"], "excluded": {"후보 중복": 1}})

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

    def test_mark(self):
        store.mark_paper(DETAIL + "NODE555", "not_interested")
        got = store.filter_unread([{"title": "표시함", "url": DETAIL + "NODE555"}])
        self.assertEqual(got["unread"], [])
        with self.assertRaises(ValueError):
            store.mark_paper("엉뚱한 값", "read")


if __name__ == "__main__":
    unittest.main()
