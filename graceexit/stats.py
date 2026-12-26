"""按天与按游戏的活跃游玩时长统计及每日上限计算。"""

from __future__ import annotations

import datetime as dt
import json

from .config import atomic_write_json, stats_path

RETENTION_DAYS = 90


def format_minutes(seconds: float) -> str:
    """将秒数格式化为可读的中文时长（如 1小时25分、18分、45秒）。"""
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec}秒"
    mins = sec // 60
    h, m = divmod(mins, 60)
    if h and m:
        return f"{h}小时{m}分"
    if h:
        return f"{h}小时"
    return f"{m}分"


class PlayStats:
    """轻量本地游玩时长记录器（自动保留近 90 天，原子落盘）。"""

    def __init__(self) -> None:
        self._data: dict = {"days": {}}
        self._dirty = False
        self.load()

    def load(self) -> None:
        try:
            with open(stats_path(), "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict) and isinstance(raw.get("days"), dict):
                self._data = raw
            else:
                self._data = {"days": {}}
        except (OSError, json.JSONDecodeError):
            self._data = {"days": {}}
        self._prune()
        self._dirty = False

    def _prune(self) -> None:
        cutoff = (dt.date.today() - dt.timedelta(days=RETENTION_DAYS)).isoformat()
        days = self._data.setdefault("days", {})
        stale = [k for k in days if k < cutoff]
        for k in stale:
            del days[k]

    def save(self, force: bool = False) -> bool:
        if not force and not self._dirty:
            return True
        self._prune()
        ok = atomic_write_json(stats_path(), self._data)
        if ok:
            self._dirty = False
        return ok

    def add_seconds(self, game_key: str, seconds: float,
                    day: str | None = None) -> None:
        if seconds <= 0 or not game_key:
            return
        day_str = day or dt.date.today().isoformat()
        bucket = self._data.setdefault("days", {}).setdefault(day_str, {})
        bucket[game_key] = round(float(bucket.get(game_key, 0.0)) + float(seconds), 2)
        self._dirty = True

    def today_breakdown(self, day: str | None = None) -> dict[str, float]:
        day_str = day or dt.date.today().isoformat()
        raw = self._data.get("days", {}).get(day_str, {})
        if not isinstance(raw, dict):
            return {}
        return {k: float(v) for k, v in raw.items() if float(v) > 0}

    def today_total_seconds(self, day: str | None = None) -> float:
        return sum(self.today_breakdown(day).values())

    def recent_days(self, count: int = 7) -> list[tuple[str, float]]:
        today = dt.date.today()
        days = self._data.get("days", {})
        out: list[tuple[str, float]] = []
        for i in range(count - 1, -1, -1):
            d = (today - dt.timedelta(days=i)).isoformat()
            raw = days.get(d, {})
            total = sum(float(v) for v in raw.values()) if isinstance(raw, dict) else 0.0
            out.append((d, total))
        return out

    def remaining_daily_seconds(self, limit_minutes: int) -> float | None:
        """若设置了每日上限（>0），返回今日剩余秒数（最小为 0）；否则返回 None。"""
        if not limit_minutes or limit_minutes <= 0:
            return None
        return max(0.0, limit_minutes * 60.0 - self.today_total_seconds())

    def reset_today(self) -> None:
        today = dt.date.today().isoformat()
        days = self._data.setdefault("days", {})
        if today in days:
            del days[today]
        self._dirty = True
        self.save(force=True)
