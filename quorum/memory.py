"""Persistent memory: how useful each reviewer has been, according to people. Never stores documents."""
from __future__ import annotations

import sqlite3
from pathlib import Path

MIN_VOTES = 5


class Memory:
    def __init__(self, path: str | Path = "quorum.db") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS votes (run TEXT, case_id INTEGER, reviewer TEXT, "
                        "useful INTEGER, PRIMARY KEY (run, case_id, reviewer))")
        self.db.execute("CREATE TABLE IF NOT EXISTS supporters (run TEXT, case_id INTEGER, reviewer TEXT, "
                        "PRIMARY KEY (run, case_id, reviewer))")

    def remember_case(self, run: str, case_id: int, reviewers: list[str]) -> None:
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO supporters VALUES (?,?,?)",
                                [(run, case_id, r) for r in reviewers])

    def vote(self, run: str, case_id: int, useful: bool) -> bool:
        rows = self.db.execute("SELECT reviewer FROM supporters WHERE run=? AND case_id=?",
                               (run, case_id)).fetchall()
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO votes VALUES (?,?,?,?)",
                                [(run, case_id, r, int(useful)) for (r,) in rows])
        return bool(rows)

    def track_record(self, reviewer: str) -> tuple[int, int]:
        """(useful votes, total votes)"""
        useful, total = self.db.execute("SELECT COALESCE(SUM(useful),0), COUNT(*) FROM votes WHERE reviewer=?",
                                        (reviewer,)).fetchone()
        return useful, total

    def is_unreliable(self, reviewer: str) -> bool:
        useful, total = self.track_record(reviewer)
        return total >= MIN_VOTES and useful / total < 0.5


class VisitorMemory(Memory):
    """The visitor's own track record, sent by their browser. Nothing is written on the server."""

    def __init__(self, votes: dict[str, tuple[int, int]]) -> None:
        super().__init__(":memory:")
        self.votes = votes

    def track_record(self, reviewer: str) -> tuple[int, int]:
        useful, total = self.votes.get(reviewer, (0, 0))
        return max(0, useful), max(0, total)
