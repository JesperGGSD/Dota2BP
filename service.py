#!/usr/bin/env python3
import argparse
import gzip
import mimetypes
import json
import posixpath
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

from bp_winrate_model import DraftWinratePredictor


BASE_URL = "https://api.opendota.com/api"
CDN_BASE = "https://cdn.cloudflare.steamstatic.com"
DEFAULT_DB = "opendota_bp.db"
WEB_DIR = Path(__file__).resolve().parent / "web"
RAW_DIR = Path(__file__).resolve().parent / "data" / "raw"
FAILURES_FILE = RAW_DIR / "failures.jsonl"
ITEMS_FILE = RAW_DIR / "items.json"
_DRAFT_WINRATE_PREDICTOR = None
TEAM_HISTORY_ALIASES = {
    10150413: [8291895],
}
TEAM_TI_POINTS = {
    10150413: 16710,  # Tundra Esports
    9572001: 14510,   # PARIVISION
    9467224: 13230,   # Aurora Gaming
    8261500: 10560,   # Xtreme Gaming
    9823272: 10400,   # Team Yandex
    7119388: 10300,   # Team Spirit
    9247354: 8125,    # Team Falcons
    2163: 4650,       # Team Liquid
    8255888: 2860,    # BetBoom Team / BB
    10020555: 2662,   # PlayTime
    2586976: 2180,    # OG
    9895392: 1975,    # Virtus.pro
}
TI_POINTS_SOURCE = "ESL Pro Tour 2025-2026 leaderboard"
MATCH_FILES_CACHE = {"signature": None, "items": []}
HERO_LANING_CACHE = {"signature": None, "items": {}}


SCHEMA = """
CREATE TABLE IF NOT EXISTS heroes (
  hero_id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  localized_name TEXT NOT NULL,
  primary_attr TEXT,
  attack_type TEXT,
  roles_json TEXT,
  img TEXT,
  icon TEXT,
  img_url TEXT,
  icon_url TEXT,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS hero_stats (
  hero_id INTEGER PRIMARY KEY,
  pro_pick INTEGER,
  pro_win INTEGER,
  pro_ban INTEGER,
  pub_pick INTEGER,
  pub_win INTEGER,
  raw_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  FOREIGN KEY (hero_id) REFERENCES heroes(hero_id)
);

CREATE TABLE IF NOT EXISTS teams (
  team_id INTEGER PRIMARY KEY,
  rating REAL,
  wins INTEGER,
  losses INTEGER,
  last_match_time INTEGER,
  name TEXT,
  tag TEXT,
  logo_url TEXT,
  raw_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_players (
  team_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,
  name TEXT,
  games_played INTEGER,
  wins INTEGER,
  is_current_team_member INTEGER,
  raw_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (team_id, account_id)
);

CREATE TABLE IF NOT EXISTS player_heroes (
  account_id INTEGER NOT NULL,
  hero_id INTEGER NOT NULL,
  games INTEGER,
  win INTEGER,
  with_games INTEGER,
  with_win INTEGER,
  against_games INTEGER,
  against_win INTEGER,
  raw_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (account_id, hero_id),
  FOREIGN KEY (hero_id) REFERENCES heroes(hero_id)
);

CREATE TABLE IF NOT EXISTS sync_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  endpoint TEXT NOT NULL,
  status TEXT NOT NULL,
  message TEXT,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS data_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_player_positions (
  team_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,
  liquipedia_id TEXT,
  liquipedia_name TEXT,
  position INTEGER NOT NULL,
  raw_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (team_id, account_id)
);

CREATE TABLE IF NOT EXISTS player_match_heroes (
  team_id INTEGER NOT NULL,
  account_id INTEGER NOT NULL,
  hero_id INTEGER NOT NULL,
  games INTEGER NOT NULL,
  wins INTEGER NOT NULL,
  last_match_time INTEGER,
  patches_json TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (team_id, account_id, hero_id)
);

CREATE TABLE IF NOT EXISTS team_hero_pairs (
  team_id INTEGER NOT NULL,
  hero1_id INTEGER NOT NULL,
  hero2_id INTEGER NOT NULL,
  games INTEGER NOT NULL,
  wins INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (team_id, hero1_id, hero2_id)
);

CREATE TABLE IF NOT EXISTS hero_vs_hero (
  hero_id INTEGER NOT NULL,
  opponent_hero_id INTEGER NOT NULL,
  games INTEGER NOT NULL,
  wins INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (hero_id, opponent_hero_id)
);

CREATE TABLE IF NOT EXISTS hero_counter_matrix (
  hero_id INTEGER NOT NULL,
  opponent_hero_id INTEGER NOT NULL,
  win_rate REAL,
  games INTEGER,
  counter_score REAL,
  patch TEXT NOT NULL DEFAULT 'all',
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (hero_id, opponent_hero_id, patch)
);

CREATE TABLE IF NOT EXISTS hero_synergy_matrix (
  hero1_id INTEGER NOT NULL,
  hero2_id INTEGER NOT NULL,
  win_rate REAL,
  games INTEGER NOT NULL,
  synergy_score REAL,
  avg_pick_order REAL,
  patch TEXT NOT NULL DEFAULT 'all',
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (hero1_id, hero2_id, patch)
);

CREATE TABLE IF NOT EXISTS team_hero_pool (
  team_id INTEGER NOT NULL,
  hero_id INTEGER NOT NULL,
  picks INTEGER NOT NULL,
  wins INTEGER NOT NULL,
  win_rate REAL,
  recent_picks INTEGER NOT NULL,
  recent_win_rate REAL,
  confidence REAL,
  patch TEXT NOT NULL DEFAULT 'all',
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (team_id, hero_id, patch)
);

CREATE TABLE IF NOT EXISTS draft_samples (
  match_id INTEGER PRIMARY KEY,
  radiant_heroes TEXT NOT NULL,
  dire_heroes TEXT NOT NULL,
  radiant_win INTEGER NOT NULL,
  radiant_team_id INTEGER,
  dire_team_id INTEGER,
  patch TEXT,
  league_id INTEGER,
  start_time INTEGER,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_roster_windows (
  team_id INTEGER PRIMARY KEY,
  current_accounts_json TEXT NOT NULL,
  first_match_time INTEGER,
  last_match_time INTEGER,
  matches_used INTEGER NOT NULL,
  boundary_match_id INTEGER,
  updated_at INTEGER NOT NULL
);
"""


HERO_CN = {
    1: "敌法师", 2: "斧王", 3: "祸乱之源", 4: "嗜血狂魔", 5: "水晶室女",
    6: "卓尔游侠", 7: "撼地者", 8: "主宰", 9: "米拉娜", 10: "变体精灵",
    11: "影魔", 12: "幻影长矛手", 13: "帕克", 14: "帕吉", 15: "剃刀",
    16: "沙王", 17: "风暴之灵", 18: "斯温", 19: "小小", 20: "复仇之魂",
    21: "风行者", 22: "宙斯", 23: "昆卡", 25: "莉娜", 26: "莱恩",
    27: "暗影萨满", 28: "斯拉达", 29: "潮汐猎人", 30: "巫医", 31: "巫妖",
    32: "力丸", 33: "谜团", 34: "修补匠", 35: "狙击手", 36: "瘟疫法师",
    37: "术士", 38: "兽王", 39: "痛苦女王", 40: "剧毒术士", 41: "虚空假面",
    42: "冥魂大帝", 43: "死亡先知", 44: "幻影刺客", 45: "帕格纳", 46: "圣堂刺客",
    47: "冥界亚龙", 48: "露娜", 49: "龙骑士", 50: "戴泽", 51: "发条技师",
    52: "拉席克", 53: "先知", 54: "噬魂鬼", 55: "黑暗贤者", 56: "克林克兹",
    57: "全能骑士", 58: "魅惑魔女", 59: "哈斯卡", 60: "暗夜魔王", 61: "育母蜘蛛",
    62: "赏金猎人", 63: "编织者", 64: "杰奇洛", 65: "蝙蝠骑士", 66: "陈",
    67: "幽鬼", 68: "远古冰魄", 69: "末日使者", 70: "熊战士", 71: "裂魂人",
    72: "矮人直升机", 73: "炼金术士", 74: "祈求者", 75: "沉默术士", 76: "殁境神蚀者",
    77: "狼人", 78: "酒仙", 79: "暗影恶魔", 80: "德鲁伊", 81: "混沌骑士",
    82: "米波", 83: "树精卫士", 84: "食人魔魔法师", 85: "不朽尸王", 86: "拉比克",
    87: "干扰者", 88: "司夜刺客", 89: "娜迦海妖", 90: "光之守卫", 91: "艾欧",
    92: "维萨吉", 93: "斯拉克", 94: "美杜莎", 95: "巨魔战将", 96: "半人马战行者",
    97: "马格纳斯", 98: "伐木机", 99: "钢背兽", 100: "巨牙海民", 101: "天怒法师",
    102: "亚巴顿", 103: "上古巨神", 104: "军团指挥官", 105: "工程师", 106: "灰烬之灵",
    107: "大地之灵", 108: "孽主", 109: "恐怖利刃", 110: "凤凰", 111: "神谕者",
    112: "寒冬飞龙", 113: "天穹守望者", 114: "齐天大圣", 119: "邪影芳灵", 120: "石鳞剑士",
    121: "天涯墨客", 123: "森海飞霞", 126: "虚无之灵", 128: "电炎绝手", 129: "玛尔斯",
    131: "百戏大王", 135: "破晓辰星", 136: "玛西", 137: "兽", 138: "琼英碧灵",
    145: "凯", 155: "拉戈",
}

ATTR_CN = {"str": "力量", "agi": "敏捷", "int": "智力", "all": "全才"}
ATTACK_CN = {"Melee": "近战", "Ranged": "远程"}
ROLE_CN = {
    "Carry": "核心",
    "Support": "辅助",
    "Nuker": "爆发",
    "Disabler": "控制",
    "Jungler": "打野",
    "Durable": "耐久",
    "Escape": "逃生",
    "Pusher": "推进",
    "Initiator": "先手",
}
ATTR_ORDER = {"str": 0, "agi": 1, "int": 2, "all": 3}
HERO_ALIASES = {
    1: ["am", "敌法"],
    6: ["小黑", "dr"],
    8: ["剑圣", "jugg"],
    11: ["sf"],
    13: ["仙女龙", "puck"],
    14: ["屠夫", "pudge"],
    17: ["蓝猫", "storm"],
    21: ["wr", "风行"],
    26: ["lion", "恶魔巫师"],
    31: ["lich"],
    35: ["火枪", "sniper"],
    39: ["女王", "qop"],
    41: ["虚空", "fv"],
    44: ["pa", "幻刺"],
    46: ["ta"],
    51: ["发条", "clock"],
    53: ["np", "先知"],
    59: ["神灵", "huskar"],
    65: ["蝙蝠", "bat"],
    69: ["doom"],
    74: ["卡尔", "invoker"],
    78: ["熊猫", "brew"],
    80: ["熊德", "ld"],
    83: ["大树", "树人", "treant"],
    86: ["rubick", "绿杖"],
    91: ["小精灵", "io"],
    98: ["伐木机", "timber"],
    99: ["刚背", "bb"],
    100: ["海民", "tusk"],
    108: ["大屁股", "underlord"],
    110: ["火鸟", "phoenix"],
    120: ["滚滚", "pango"],
    123: ["小松鼠", "hoodwink"],
    129: ["mars"],
    136: ["marci"],
}
ITEMS_BY_ID = None


class FetchError(RuntimeError):
    pass


class OpenDotaClient:
    def __init__(self, base_url, api_key=None, request_delay=1.0, raw_dir=RAW_DIR, max_retries=2):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.request_delay = max(1.0, request_delay)
        self.max_retries = max_retries
        self.raw_dir = Path(raw_dir)
        self.failures = []
        self.last_request_at = 0.0

    def get(self, path, cache_path=None):
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                payload = self._get_once(path)
                if cache_path:
                    self.write_raw(cache_path, payload)
                return payload
            except Exception as error:
                last_error = error
                if attempt < self.max_retries:
                    print(f"request failed for {path}, retry {attempt + 1}/{self.max_retries}: {error}", flush=True)
                    continue

        self.record_failure(path, str(last_error), cache_path)
        raise FetchError(f"failed after {self.max_retries + 1} attempts: {path}") from last_error

    def _get_once(self, path):
        elapsed = time.monotonic() - self.last_request_at
        if self.last_request_at and elapsed < self.request_delay:
            time.sleep(self.request_delay - elapsed)

        params = {}
        if self.api_key:
            params["api_key"] = self.api_key

        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"

        request = urllib.request.Request(url, headers={"User-Agent": "bp-local-sync/1.0"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {error.code} from {path}: {detail}") from error
        finally:
            self.last_request_at = time.monotonic()

        return json.loads(body)

    def write_raw(self, cache_path, payload):
        path = self.raw_dir / cache_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def record_failure(self, endpoint, error, cache_path=None):
        item = {
            "endpoint": endpoint,
            "cache_path": str(cache_path) if cache_path else None,
            "error": error,
            "created_at": now(),
        }
        self.failures.append(item)
        FAILURES_FILE.parent.mkdir(parents=True, exist_ok=True)
        with FAILURES_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(item, ensure_ascii=False) + "\n")


class LiquipediaClient:
    def __init__(self, request_delay=2.0, refresh=False):
        self.base_url = "https://liquipedia.net/dota2/api.php"
        self.request_delay = max(2.0, request_delay)
        self.refresh = refresh
        self.last_request_at = 0.0

    def get_wikitext(self, page):
        cache_path = RAW_DIR / "liquipedia" / f"{page}.json"
        if cache_path.is_file() and not self.refresh:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            return payload.get("parse", {}).get("wikitext", {}).get("*", "")

        elapsed = time.monotonic() - self.last_request_at
        if self.last_request_at and elapsed < self.request_delay:
            time.sleep(self.request_delay - elapsed)

        params = {
            "action": "parse",
            "page": page,
            "prop": "wikitext",
            "format": "json",
        }
        url = f"{self.base_url}?{urllib.parse.urlencode(params)}"
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "BPKnowledgeBase/0.1 (local roster validation; contact: local@example.com)",
                "Accept-Encoding": "gzip",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = response.read()
        finally:
            self.last_request_at = time.monotonic()

        if body[:2] == b"\x1f\x8b":
            body = gzip.decompress(body)
        payload = json.loads(body.decode("utf-8"))
        if "error" in payload:
            raise FetchError(payload["error"].get("info", "Liquipedia API error"))
        self.write_raw(page, payload)
        return payload.get("parse", {}).get("wikitext", {}).get("*", "")

    def write_raw(self, page, payload):
        path = RAW_DIR / "liquipedia" / f"{page}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def recreate_bp_analysis_tables(conn):
    conn.executescript(
        """
        DROP TABLE IF EXISTS draft_samples;
        DROP TABLE IF EXISTS hero_counter_matrix;
        DROP TABLE IF EXISTS hero_synergy_matrix;
        DROP TABLE IF EXISTS team_hero_pool;

        CREATE TABLE draft_samples (
          match_id INTEGER PRIMARY KEY,
          radiant_heroes TEXT NOT NULL,
          dire_heroes TEXT NOT NULL,
          radiant_win INTEGER NOT NULL,
          radiant_team_id INTEGER,
          dire_team_id INTEGER,
          patch TEXT,
          league_id INTEGER,
          start_time INTEGER,
          updated_at INTEGER NOT NULL
        );

        CREATE TABLE hero_counter_matrix (
          hero_id INTEGER NOT NULL,
          opponent_hero_id INTEGER NOT NULL,
          win_rate REAL,
          games INTEGER,
          counter_score REAL,
          patch TEXT NOT NULL DEFAULT 'all',
          updated_at INTEGER NOT NULL,
          PRIMARY KEY (hero_id, opponent_hero_id, patch)
        );

        CREATE TABLE hero_synergy_matrix (
          hero1_id INTEGER NOT NULL,
          hero2_id INTEGER NOT NULL,
          win_rate REAL,
          games INTEGER NOT NULL,
          synergy_score REAL,
          avg_pick_order REAL,
          patch TEXT NOT NULL DEFAULT 'all',
          updated_at INTEGER NOT NULL,
          PRIMARY KEY (hero1_id, hero2_id, patch)
        );

        CREATE TABLE team_hero_pool (
          team_id INTEGER NOT NULL,
          hero_id INTEGER NOT NULL,
          picks INTEGER NOT NULL,
          wins INTEGER NOT NULL,
          win_rate REAL,
          recent_picks INTEGER NOT NULL,
          recent_win_rate REAL,
          confidence REAL,
          patch TEXT NOT NULL DEFAULT 'all',
          updated_at INTEGER NOT NULL,
          PRIMARY KEY (team_id, hero_id, patch)
        );
        """
    )
    conn.commit()


def now():
    return int(time.time())


def json_text(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def cdn_url(path):
    if not path:
        return None
    return f"{CDN_BASE}{path}"


def log_sync(conn, endpoint, status, message=None):
    conn.execute(
        "INSERT INTO sync_log (endpoint, status, message, created_at) VALUES (?, ?, ?, ?)",
        (endpoint, status, message, now()),
    )
    conn.commit()


def sync_heroes(conn, client):
    endpoint = "/heroes"
    heroes = client.get(endpoint, "heroes.json")
    timestamp = now()
    rows = [
        (
            hero["id"],
            hero.get("name"),
            hero.get("localized_name"),
            hero.get("primary_attr"),
            hero.get("attack_type"),
            json_text(hero.get("roles") or []),
            None,
            None,
            None,
            None,
            timestamp,
        )
        for hero in heroes
    ]
    conn.executemany(
        """
        INSERT INTO heroes (
          hero_id, name, localized_name, primary_attr, attack_type, roles_json,
          img, icon, img_url, icon_url, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(hero_id) DO UPDATE SET
          name=excluded.name,
          localized_name=excluded.localized_name,
          primary_attr=excluded.primary_attr,
          attack_type=excluded.attack_type,
          roles_json=excluded.roles_json,
          updated_at=excluded.updated_at
        """,
        rows,
    )
    conn.commit()
    log_sync(conn, endpoint, "ok", f"{len(rows)} heroes")
    return len(rows)


def sync_hero_stats(conn, client):
    endpoint = "/heroStats"
    stats = client.get(endpoint, "hero_stats.json")
    timestamp = now()
    hero_rows = []
    stat_rows = []

    for item in stats:
        hero_id = item["id"]
        img = item.get("img")
        icon = item.get("icon")
        hero_rows.append((hero_id, img, icon, cdn_url(img), cdn_url(icon), timestamp))
        stat_rows.append(
            (
                hero_id,
                item.get("pro_pick"),
                item.get("pro_win"),
                item.get("pro_ban"),
                item.get("pub_pick"),
                item.get("pub_win"),
                json_text(item),
                timestamp,
            )
        )

    conn.executemany(
        """
        UPDATE heroes
        SET img=?, icon=?, img_url=?, icon_url=?, updated_at=?
        WHERE hero_id=?
        """,
        [(img, icon, img_url, icon_url, timestamp, hero_id) for hero_id, img, icon, img_url, icon_url, timestamp in hero_rows],
    )
    conn.executemany(
        """
        INSERT INTO hero_stats (
          hero_id, pro_pick, pro_win, pro_ban, pub_pick, pub_win, raw_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(hero_id) DO UPDATE SET
          pro_pick=excluded.pro_pick,
          pro_win=excluded.pro_win,
          pro_ban=excluded.pro_ban,
          pub_pick=excluded.pub_pick,
          pub_win=excluded.pub_win,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        stat_rows,
    )
    conn.commit()
    log_sync(conn, endpoint, "ok", f"{len(stat_rows)} hero stats")
    return len(stat_rows)


def sync_teams(conn, client, limit=None):
    endpoint = "/teams"
    teams = client.get(endpoint, "teams.json")
    if limit:
        teams = teams[:limit]

    timestamp = now()
    rows = [
        (
            team.get("team_id"),
            team.get("rating"),
            team.get("wins"),
            team.get("losses"),
            team.get("last_match_time"),
            team.get("name"),
            team.get("tag"),
            team.get("logo_url"),
            json_text(team),
            timestamp,
        )
        for team in teams
        if team.get("team_id") is not None
    ]
    conn.executemany(
        """
        INSERT INTO teams (
          team_id, rating, wins, losses, last_match_time, name, tag, logo_url,
          raw_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(team_id) DO UPDATE SET
          rating=excluded.rating,
          wins=excluded.wins,
          losses=excluded.losses,
          last_match_time=excluded.last_match_time,
          name=excluded.name,
          tag=excluded.tag,
          logo_url=excluded.logo_url,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        rows,
    )
    conn.commit()
    log_sync(conn, endpoint, "ok", f"{len(rows)} teams")
    return len(rows)


def sync_team_players(conn, client, team_id, current_only=False, replace_team=False):
    endpoint = f"/teams/{team_id}/players"
    players = client.get(endpoint, f"team_players/{team_id}.json")
    timestamp = now()
    if replace_team:
        conn.execute("DELETE FROM team_players WHERE team_id = ?", (team_id,))

    rows = [
        (
            team_id,
            player.get("account_id"),
            player.get("name"),
            player.get("games_played"),
            player.get("wins"),
            1 if player.get("is_current_team_member") else 0,
            json_text(player),
            timestamp,
        )
        for player in players
        if player.get("account_id") is not None
        and (not current_only or player.get("is_current_team_member"))
    ]
    conn.executemany(
        """
        INSERT INTO team_players (
          team_id, account_id, name, games_played, wins, is_current_team_member,
          raw_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(team_id, account_id) DO UPDATE SET
          name=excluded.name,
          games_played=excluded.games_played,
          wins=excluded.wins,
          is_current_team_member=excluded.is_current_team_member,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        rows,
    )
    conn.commit()
    log_sync(conn, endpoint, "ok", f"{len(rows)} players")
    return len(rows)


def delete_team(conn, team_id):
    conn.execute("DELETE FROM team_players WHERE team_id = ?", (team_id,))
    conn.execute("DELETE FROM teams WHERE team_id = ?", (team_id,))
    conn.commit()


def sync_player_heroes(conn, client, account_id):
    endpoint = f"/players/{account_id}/heroes"
    heroes = client.get(endpoint, f"player_heroes/{account_id}.json")
    timestamp = now()
    rows = [
        (
            account_id,
            item.get("hero_id"),
            item.get("games"),
            item.get("win"),
            item.get("with_games"),
            item.get("with_win"),
            item.get("against_games"),
            item.get("against_win"),
            json_text(item),
            timestamp,
        )
        for item in heroes
        if item.get("hero_id") is not None
    ]
    conn.executemany(
        """
        INSERT INTO player_heroes (
          account_id, hero_id, games, win, with_games, with_win,
          against_games, against_win, raw_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(account_id, hero_id) DO UPDATE SET
          games=excluded.games,
          win=excluded.win,
          with_games=excluded.with_games,
          with_win=excluded.with_win,
          against_games=excluded.against_games,
          against_win=excluded.against_win,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        rows,
    )
    conn.commit()
    log_sync(conn, endpoint, "ok", f"{len(rows)} player heroes")
    return len(rows)


def fetch_team_matches(client, team_id):
    endpoint = f"/teams/{team_id}/matches"
    return client.get(endpoint, f"team_matches/{team_id}.json")


def fetch_match(client, match_id):
    endpoint = f"/matches/{match_id}"
    return client.get(endpoint, f"matches/{match_id}.json")


def fetch_hero_matchups(client, hero_id):
    endpoint = f"/heroes/{hero_id}/matchups"
    return client.get(endpoint, f"hero_matchups/{hero_id}.json")


def fetch_patches(client):
    endpoint = "/constants/patch"
    return client.get(endpoint, "patches.json")


def set_meta(conn, key, value):
    conn.execute(
        """
        INSERT INTO data_meta (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
          value=excluded.value,
          updated_at=excluded.updated_at
        """,
        (key, json_text(value), now()),
    )
    conn.commit()


def get_meta(conn, key, default=None):
    row = conn.execute("SELECT value FROM data_meta WHERE key = ?", (key,)).fetchone()
    if not row:
        return default
    return json.loads(row["value"])


def patch_names():
    path = RAW_DIR / "patches.json"
    if not path.is_file():
        return {}
    try:
        patches = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    names = {}
    for item in patches:
        patch_id = item.get("id")
        patch_name = item.get("name")
        if patch_id is not None and patch_name:
            names[int(patch_id)] = patch_name
    return names


def normalize_name(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").lower())


def normalize_variants(value):
    base = normalize_name(value)
    variants = {base}
    variants.add(base.replace("1", "i"))
    variants.add(base.replace("0", "o"))
    return {variant for variant in variants if variant}


def liquipedia_page_name(team_name):
    return (team_name or "").strip().replace(" ", "_")


def parse_template_params(text):
    params = {}
    for part in text.split("|")[1:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        value = re.sub(r"<ref[^>]*>.*?</ref>", "", value)
        value = re.sub(r"<ref[^/]*/>", "", value)
        value = re.sub(r"\[\[([^|\]]*\|)?([^\]]+)\]\]", r"\2", value)
        params[key.strip()] = value.strip()
    return params


def parse_active_roster(wikitext):
    match = re.search(r"\{\{Squad\|status=active(?P<body>.*?)\n\}\}", wikitext, re.S)
    if not match:
        return []
    roster = []
    for person in re.findall(r"\{\{Person\|([^{}]+)\}\}", match.group("body")):
        params = parse_template_params("Person|" + person)
        position = params.get("position")
        if not position or not str(position).isdigit():
            continue
        roster.append({
            "id": params.get("id"),
            "name": params.get("name"),
            "position": int(position),
            "link": params.get("link"),
            "flag": params.get("flag"),
        })
    return roster


def sync_liquipedia_rosters(args):
    conn = connect(args.db)
    init_db(conn)
    client = LiquipediaClient(args.request_delay, args.refresh)
    rows = conn.execute(
        """
        SELECT team_id, name
        FROM teams
        ORDER BY last_match_time DESC, rating DESC
        """
    ).fetchall()
    summary = {"teams": len(rows), "matched_players": 0, "unmatched_players": 0, "failed_teams": 0}
    try:
        for index, team in enumerate(rows, start=1):
            page = liquipedia_page_name(team["name"])
            print(f"[{index}/{len(rows)}] syncing Liquipedia roster for {team['name']}", flush=True)
            try:
                roster = parse_active_roster(client.get_wikitext(page))
            except Exception as error:
                summary["failed_teams"] += 1
                log_sync(conn, f"liquipedia:{page}", "failed", str(error))
                print(f"failed Liquipedia roster for {team['name']}: {error}", flush=True)
                continue

            players = list_team_players(conn, team["team_id"])
            by_name = {}
            for player in players:
                for variant in normalize_variants(player.get("name")):
                    by_name[variant] = player
            matched_accounts = set()
            for item in roster:
                candidates = sorted(normalize_variants(item.get("id")) | normalize_variants(item.get("name")))
                player = next((by_name.get(candidate) for candidate in candidates if candidate in by_name), None)
                if not player:
                    summary["unmatched_players"] += 1
                    continue
                matched_accounts.add(player["account_id"])
                conn.execute(
                    """
                    INSERT INTO team_player_positions (
                      team_id, account_id, liquipedia_id, liquipedia_name,
                      position, raw_json, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(team_id, account_id) DO UPDATE SET
                      liquipedia_id=excluded.liquipedia_id,
                      liquipedia_name=excluded.liquipedia_name,
                      position=excluded.position,
                      raw_json=excluded.raw_json,
                      updated_at=excluded.updated_at
                    """,
                    (
                        team["team_id"],
                        player["account_id"],
                        item.get("id"),
                        item.get("name"),
                        item["position"],
                        json_text(item),
                        now(),
                    ),
                )
                summary["matched_players"] += 1
            if args.prune_players and len(roster) >= 5 and len(matched_accounts) >= 5:
                placeholders = ",".join("?" for _ in matched_accounts)
                conn.execute(
                    f"""
                    DELETE FROM team_players
                    WHERE team_id = ?
                      AND account_id NOT IN ({placeholders})
                    """,
                    [team["team_id"], *matched_accounts],
                )
            conn.commit()
    finally:
        conn.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def prune_teams_to_xg_opponents(conn, keep_team_ids):
    placeholders = ",".join("?" for _ in keep_team_ids)
    conn.execute(f"DELETE FROM teams WHERE team_id NOT IN ({placeholders})", keep_team_ids)
    conn.execute(f"DELETE FROM team_players WHERE team_id NOT IN ({placeholders})", keep_team_ids)
    conn.commit()


def sync_xg(args):
    conn = connect(args.db)
    init_db(conn)
    client = OpenDotaClient(BASE_URL, args.api_key, args.request_delay, max_retries=args.max_retries)
    cutoff = now() - args.months * 30 * 86400
    summary = {"failures": 0, "xg_team_id": args.team_id, "months": args.months}

    try:
        try:
            sync_teams(conn, client, None)
        except FetchError as error:
            log_sync(conn, "/teams", "failed", str(error))

        try:
            fetch_patches(client)
        except FetchError as error:
            log_sync(conn, "/constants/patch", "failed", str(error))

        matches = fetch_team_matches(client, args.team_id)
        recent_matches = [
            match for match in matches
            if match.get("start_time") and match["start_time"] >= cutoff
        ]
        summary["xg_recent_matches"] = len(recent_matches)

        opponent_ids = {
            match.get("opposing_team_id")
            for match in recent_matches
            if match.get("opposing_team_id")
        }
        keep_team_ids = sorted(opponent_ids | {args.team_id})
        summary["xg_opponents"] = len(opponent_ids)

        patch_counts = {}
        match_failed = 0
        match_ids = [match.get("match_id") for match in recent_matches if match.get("match_id")]
        for index, match_id in enumerate(match_ids, start=1):
            print(f"[{index}/{len(match_ids)}] syncing XG match {match_id}", flush=True)
            try:
                detail = fetch_match(client, match_id)
                patch = detail.get("patch")
                if patch is not None:
                    patch_counts[str(patch)] = patch_counts.get(str(patch), 0) + 1
            except FetchError as error:
                match_failed += 1
                log_sync(conn, f"/matches/{match_id}", "failed", str(error))
                print(f"failed XG match {match_id}: {error}", flush=True)

        if args.prune_teams:
            prune_teams_to_xg_opponents(conn, keep_team_ids)

        names = patch_names()
        patches = [
            {
                "patch": int(patch),
                "name": names.get(int(patch), f"Patch {patch}"),
                "matches": count,
            }
            for patch, count in sorted(patch_counts.items(), key=lambda item: int(item[0]), reverse=True)
        ]
        meta = {
            "source": "XG 近 6 个月比赛",
            "team_id": args.team_id,
            "months": args.months,
            "cutoff": cutoff,
            "matches": len(recent_matches),
            "opponents": len(opponent_ids),
            "patches": patches,
            "updated_at": now(),
        }
        set_meta(conn, "version_summary", meta)

        summary["matches_failed"] = match_failed
        summary["teams_after_prune"] = conn.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
        summary["patches"] = patches
    finally:
        summary["failures"] = len(client.failures)
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def current_team_ids(conn):
    rows = conn.execute("SELECT team_id FROM teams ORDER BY last_match_time DESC, rating DESC").fetchall()
    return [row["team_id"] for row in rows]


def sync_rosters(args):
    conn = connect(args.db)
    init_db(conn)
    client = OpenDotaClient(BASE_URL, args.api_key, args.request_delay, max_retries=args.max_retries)
    team_ids = current_team_ids(conn)
    summary = {
        "teams_checked": len(team_ids),
        "teams_deleted": 0,
        "team_players": 0,
        "team_players_failed": 0,
        "failures": 0,
    }

    try:
        for index, team_id in enumerate(team_ids, start=1):
            print(f"[{index}/{len(team_ids)}] verifying roster for team {team_id}", flush=True)
            try:
                count = sync_team_players(
                    conn,
                    client,
                    team_id,
                    current_only=True,
                    replace_team=True,
                )
                summary["team_players"] += count
                if count < args.min_players:
                    delete_team(conn, team_id)
                    summary["teams_deleted"] += 1
                    print(f"deleted team {team_id}: only {count} current players", flush=True)
            except FetchError as error:
                summary["team_players_failed"] += 1
                log_sync(conn, f"/teams/{team_id}/players", "failed", str(error))
                print(f"failed roster for team {team_id}: {error}", flush=True)
    finally:
        summary["failures"] = len(client.failures)
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def calibrate_rosters_from_matches(args):
    conn = connect(args.db)
    init_db(conn)
    team_ids = current_team_ids(conn)
    summary = {"teams_checked": len(team_ids), "teams_updated": 0, "players_removed": 0, "teams_without_match_sample": 0}

    try:
        for team_id in team_ids:
            players = list_team_players(conn, team_id)
            if len(players) <= args.max_players:
                continue
            current_accounts = {player["account_id"] for player in players}
            latest_side = None
            for _, match in iter_match_files_newest_first():
                is_radiant = team_side(match, team_id)
                if is_radiant is None:
                    continue
                side_accounts = {
                    player.get("account_id")
                    for player in match.get("players") or []
                    if (player.get("player_slot", 0) < 128) == is_radiant
                    and player.get("account_id") is not None
                }
                if len(side_accounts) == 5 and len(side_accounts & current_accounts) >= args.min_overlap:
                    latest_side = side_accounts
                    break
            if not latest_side:
                summary["teams_without_match_sample"] += 1
                continue

            placeholders = ",".join("?" for _ in latest_side)
            before = len(players)
            conn.execute(
                f"""
                DELETE FROM team_players
                WHERE team_id = ?
                  AND account_id NOT IN ({placeholders})
                """,
                [team_id, *latest_side],
            )
            conn.execute(
                f"""
                DELETE FROM team_player_positions
                WHERE team_id = ?
                  AND account_id NOT IN ({placeholders})
                """,
                [team_id, *latest_side],
            )
            after = conn.execute(
                "SELECT COUNT(*) FROM team_players WHERE team_id = ? AND is_current_team_member = 1",
                (team_id,),
            ).fetchone()[0]
            if after < before:
                summary["teams_updated"] += 1
                summary["players_removed"] += before - after
                print(f"calibrated team {team_id}: {before} -> {after}", flush=True)
        conn.commit()
    finally:
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def cached_team_match_ids(team_ids, per_team_limit=0):
    candidates = {}
    for team_id in team_ids:
        path = RAW_DIR / "team_matches" / f"{team_id}.json"
        if not path.is_file():
            continue
        try:
            matches = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        limited = matches[:per_team_limit] if per_team_limit else matches
        for match in limited:
            match_id = match.get("match_id")
            if match_id is None:
                continue
            current = candidates.get(match_id)
            start_time = match.get("start_time") or 0
            if not current or start_time > current.get("start_time", 0):
                candidates[match_id] = {
                    "match_id": match_id,
                    "start_time": start_time,
                    "team_id": team_id,
                }
    return sorted(candidates.values(), key=lambda item: item["start_time"], reverse=True)


def backfill_match_details(args):
    conn = connect(args.db)
    init_db(conn)
    client = OpenDotaClient(BASE_URL, args.api_key, args.request_delay, max_retries=args.max_retries)
    if args.team_id:
        team_ids = args.team_id
    else:
        team_ids = current_team_ids(conn)

    summary = {
        "teams": len(team_ids),
        "team_matches_refreshed": 0,
        "team_matches_failed": 0,
        "candidates": 0,
        "matches_synced": 0,
        "matches_skipped": 0,
        "matches_failed": 0,
        "failures": 0,
    }

    try:
        if args.refresh_team_matches:
            for index, team_id in enumerate(team_ids, start=1):
                print(f"[{index}/{len(team_ids)}] refreshing match list for team {team_id}", flush=True)
                try:
                    fetch_team_matches(client, team_id)
                    summary["team_matches_refreshed"] += 1
                except FetchError as error:
                    summary["team_matches_failed"] += 1
                    log_sync(conn, f"/teams/{team_id}/matches", "failed", str(error))
                    print(f"failed match list for team {team_id}: {error}", flush=True)

        candidates = cached_team_match_ids(team_ids, args.per_team_limit)
        summary["candidates"] = len(candidates)
        to_fetch = []
        for item in candidates:
            cache_path = f"matches/{item['match_id']}.json"
            if cached_raw_exists(cache_path) and not args.refresh_matches:
                summary["matches_skipped"] += 1
                continue
            to_fetch.append(item["match_id"])
            if args.max_matches and len(to_fetch) >= args.max_matches:
                break

        for index, match_id in enumerate(to_fetch, start=1):
            print(f"[{index}/{len(to_fetch)}] syncing match {match_id}", flush=True)
            try:
                fetch_match(client, match_id)
                summary["matches_synced"] += 1
            except FetchError as error:
                summary["matches_failed"] += 1
                log_sync(conn, f"/matches/{match_id}", "failed", str(error))
                print(f"failed match {match_id}: {error}", flush=True)
    finally:
        summary["failures"] = len(client.failures)
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def build_match_hero_pools(args):
    conn = connect(args.db)
    init_db(conn)
    team_ids = {row["team_id"] for row in conn.execute("SELECT team_id FROM teams").fetchall()}
    conn.execute("DELETE FROM player_match_heroes")
    aggregates = {}
    files = sorted((RAW_DIR / "matches").glob("*.json"))
    summary = {"match_files": len(files), "matches_used": 0, "records": 0}

    for path in files:
        try:
            match = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        radiant_team_id = match.get("radiant_team_id")
        dire_team_id = match.get("dire_team_id")
        if radiant_team_id not in team_ids and dire_team_id not in team_ids:
            continue

        summary["matches_used"] += 1
        radiant_win = bool(match.get("radiant_win"))
        patch = match.get("patch")
        start_time = match.get("start_time")
        for player in match.get("players") or []:
            account_id = player.get("account_id")
            hero_id = player.get("hero_id")
            if account_id is None or hero_id is None:
                continue
            is_radiant = player.get("player_slot", 0) < 128
            team_id = radiant_team_id if is_radiant else dire_team_id
            if team_id not in team_ids:
                continue
            key = (team_id, account_id, hero_id)
            item = aggregates.setdefault(key, {"games": 0, "wins": 0, "patches": {}, "last_match_time": 0})
            item["games"] += 1
            if radiant_win == is_radiant:
                item["wins"] += 1
            if patch is not None:
                item["patches"][str(patch)] = item["patches"].get(str(patch), 0) + 1
            if start_time and start_time > item["last_match_time"]:
                item["last_match_time"] = start_time

    timestamp = now()
    rows = [
        (
            team_id,
            account_id,
            hero_id,
            item["games"],
            item["wins"],
            item["last_match_time"] or None,
            json_text(item["patches"]),
            timestamp,
        )
        for (team_id, account_id, hero_id), item in aggregates.items()
    ]
    conn.executemany(
        """
        INSERT INTO player_match_heroes (
          team_id, account_id, hero_id, games, wins, last_match_time,
          patches_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
    summary["records"] = len(rows)
    conn.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def current_team_account_sets(conn):
    teams = {}
    for row in conn.execute(
        """
        SELECT team_id, account_id
        FROM team_players
        WHERE is_current_team_member = 1
        ORDER BY team_id, account_id
        """
    ).fetchall():
        teams.setdefault(row["team_id"], set()).add(row["account_id"])
    return {team_id: accounts for team_id, accounts in teams.items() if len(accounts) >= 5}


def match_side_players(match, is_radiant):
    players = []
    for player in match.get("players") or []:
        slot = player.get("player_slot", 0)
        player_is_radiant = slot < 128
        if player_is_radiant != is_radiant:
            continue
        account_id = player.get("account_id")
        hero_id = player.get("hero_id")
        if account_id is not None and hero_id is not None:
            players.append((account_id, hero_id))
    return players


def iter_match_files_newest_first():
    paths = sorted((RAW_DIR / "matches").glob("*.json"))
    signature = tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in paths)
    if MATCH_FILES_CACHE["signature"] != signature:
        matches = []
        for path in paths:
            try:
                match = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            matches.append((match.get("start_time") or 0, path, match))
        MATCH_FILES_CACHE["signature"] = signature
        MATCH_FILES_CACHE["items"] = sorted(matches, key=lambda item: item[0], reverse=True)
    for _, path, match in MATCH_FILES_CACHE["items"]:
        yield path, match


def match_files_signature():
    paths = sorted((RAW_DIR / "matches").glob("*.json"))
    return tuple((str(path), path.stat().st_mtime_ns, path.stat().st_size) for path in paths)


def build_current_roster_analytics(args):
    conn = connect(args.db)
    init_db(conn)
    team_accounts = current_team_account_sets(conn)
    conn.execute("DELETE FROM player_match_heroes")
    conn.execute("DELETE FROM team_hero_pairs")
    conn.execute("DELETE FROM hero_vs_hero")
    conn.execute("DELETE FROM team_roster_windows")

    player_heroes = {}
    hero_pairs = {}
    hero_vs = {}
    windows = {
        team_id: {
            "accounts": accounts,
            "used": 0,
            "first": None,
            "last": None,
            "boundary": None,
            "closed": False,
        }
        for team_id, accounts in team_accounts.items()
    }
    summary = {"teams": len(team_accounts), "matches_used": 0, "boundary_count": 0}

    for _, match in iter_match_files_newest_first():
        radiant_team_id = match.get("radiant_team_id")
        dire_team_id = match.get("dire_team_id")
        radiant_win = bool(match.get("radiant_win"))
        start_time = match.get("start_time")
        patch = match.get("patch")
        sides = [
            (radiant_team_id, True, radiant_win, match_side_players(match, True), match_side_players(match, False)),
            (dire_team_id, False, not radiant_win, match_side_players(match, False), match_side_players(match, True)),
        ]

        for team_id, is_radiant, won, side_players, opponent_players in sides:
            if team_id not in windows or windows[team_id]["closed"]:
                continue
            current_accounts = windows[team_id]["accounts"]
            side_accounts = {account_id for account_id, _ in side_players}
            if not current_accounts.issubset(side_accounts):
                if windows[team_id]["used"] > 0:
                    windows[team_id]["closed"] = True
                    windows[team_id]["boundary"] = match.get("match_id")
                    summary["boundary_count"] += 1
                continue

            windows[team_id]["used"] += 1
            windows[team_id]["first"] = start_time if windows[team_id]["first"] is None else min(windows[team_id]["first"], start_time)
            windows[team_id]["last"] = start_time if windows[team_id]["last"] is None else max(windows[team_id]["last"], start_time)
            summary["matches_used"] += 1

            side_heroes = [hero_id for account_id, hero_id in side_players if account_id in current_accounts]
            opponent_heroes = [hero_id for _, hero_id in opponent_players]
            for account_id, hero_id in side_players:
                if account_id not in current_accounts:
                    continue
                key = (team_id, account_id, hero_id)
                item = player_heroes.setdefault(key, {"games": 0, "wins": 0, "patches": {}, "last": 0})
                item["games"] += 1
                item["wins"] += 1 if won else 0
                item["last"] = max(item["last"], start_time or 0)
                if patch is not None:
                    item["patches"][str(patch)] = item["patches"].get(str(patch), 0) + 1

            for index, hero1 in enumerate(sorted(side_heroes)):
                for hero2 in sorted(side_heroes)[index + 1:]:
                    key = (team_id, hero1, hero2)
                    item = hero_pairs.setdefault(key, {"games": 0, "wins": 0})
                    item["games"] += 1
                    item["wins"] += 1 if won else 0

            for hero_id in side_heroes:
                for opponent_hero_id in opponent_heroes:
                    key = (hero_id, opponent_hero_id)
                    item = hero_vs.setdefault(key, {"games": 0, "wins": 0})
                    item["games"] += 1
                    item["wins"] += 1 if won else 0

    timestamp = now()
    conn.executemany(
        """
        INSERT INTO player_match_heroes (
          team_id, account_id, hero_id, games, wins, last_match_time,
          patches_json, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (team_id, account_id, hero_id, item["games"], item["wins"], item["last"] or None, json_text(item["patches"]), timestamp)
            for (team_id, account_id, hero_id), item in player_heroes.items()
        ],
    )
    conn.executemany(
        """
        INSERT INTO team_hero_pairs (team_id, hero1_id, hero2_id, games, wins, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [(team_id, hero1, hero2, item["games"], item["wins"], timestamp) for (team_id, hero1, hero2), item in hero_pairs.items()],
    )
    conn.executemany(
        """
        INSERT INTO hero_vs_hero (hero_id, opponent_hero_id, games, wins, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        [(hero_id, opponent_hero_id, item["games"], item["wins"], timestamp) for (hero_id, opponent_hero_id), item in hero_vs.items()],
    )
    conn.executemany(
        """
        INSERT INTO team_roster_windows (
          team_id, current_accounts_json, first_match_time, last_match_time,
          matches_used, boundary_match_id, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                team_id,
                json_text(sorted(window["accounts"])),
                window["first"],
                window["last"],
                window["used"],
                window["boundary"],
                timestamp,
            )
            for team_id, window in windows.items()
        ],
    )
    conn.commit()
    summary["player_hero_records"] = len(player_heroes)
    summary["hero_pair_records"] = len(hero_pairs)
    summary["hero_vs_records"] = len(hero_vs)
    conn.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def match_pick_hero_ids(match, is_radiant):
    team_value = 0 if is_radiant else 1
    picks = []
    for item in sorted(match.get("picks_bans") or [], key=lambda value: value.get("order") or 0):
        if item.get("is_pick") and item.get("team") == team_value and item.get("hero_id") is not None:
            picks.append(item["hero_id"])
    if len(picks) >= 5:
        return picks[:5]

    heroes = []
    for player in match.get("players") or []:
        if (player.get("player_slot", 0) < 128) == is_radiant and player.get("hero_id") is not None:
            heroes.append(player["hero_id"])
    return heroes[:5]


def match_pick_order_map(match):
    orders = {}
    for item in sorted(match.get("picks_bans") or [], key=lambda value: value.get("order") or 0):
        if item.get("is_pick") and item.get("hero_id") is not None and item.get("order") is not None:
            orders[item["hero_id"]] = item["order"] + 1
    return orders


def build_bp_matrices(args):
    conn = connect(args.db)
    init_db(conn)
    recreate_bp_analysis_tables(conn)

    draft_rows = []
    synergy = {}
    counter = {}
    hero_totals = {}
    team_pool = {}
    max_start_time = 0
    parsed_matches = []
    timestamp = now()
    for _, match in iter_match_files_newest_first():
        match_id = match.get("match_id")
        if not match_id or match.get("radiant_win") is None:
            continue
        radiant_heroes = match_pick_hero_ids(match, True)
        dire_heroes = match_pick_hero_ids(match, False)
        if len(set(radiant_heroes)) != 5 or len(set(dire_heroes)) != 5:
            continue

        patch = str(match.get("patch")) if match.get("patch") is not None else "unknown"
        patches = [patch, "all"]
        start_time = match.get("start_time") or 0
        max_start_time = max(max_start_time, start_time)
        radiant_team_id = match.get("radiant_team_id")
        dire_team_id = match.get("dire_team_id")
        radiant_win = 1 if match.get("radiant_win") else 0
        draft_rows.append((
            match_id,
            json_text(radiant_heroes),
            json_text(dire_heroes),
            radiant_win,
            radiant_team_id,
            dire_team_id,
            patch,
            match.get("leagueid"),
            start_time or None,
            timestamp,
        ))
        parsed_matches.append((patches, start_time, radiant_team_id, dire_team_id, radiant_heroes, dire_heroes, bool(radiant_win), match_pick_order_map(match)))

    recent_cutoff = max_start_time - 90 * 86400 if max_start_time else 0
    for patches, start_time, radiant_team_id, dire_team_id, radiant_heroes, dire_heroes, radiant_won, pick_orders in parsed_matches:
        for patch_key in patches:
            for heroes, enemy_heroes, team_id, won in [
                (radiant_heroes, dire_heroes, radiant_team_id, radiant_won),
                (dire_heroes, radiant_heroes, dire_team_id, not radiant_won),
            ]:
                for hero_id in sorted(set(heroes)):
                    hero_item = hero_totals.setdefault((patch_key, hero_id), {"games": 0, "wins": 0})
                    hero_item["games"] += 1
                    hero_item["wins"] += 1 if won else 0
                    if team_id:
                        pool_item = team_pool.setdefault((patch_key, team_id, hero_id), {"picks": 0, "wins": 0, "recent_picks": 0, "recent_wins": 0})
                        pool_item["picks"] += 1
                        pool_item["wins"] += 1 if won else 0
                        if start_time >= recent_cutoff:
                            pool_item["recent_picks"] += 1
                            pool_item["recent_wins"] += 1 if won else 0
                    for opponent_hero_id in sorted(set(enemy_heroes)):
                        item = counter.setdefault((patch_key, hero_id, opponent_hero_id), {"games": 0, "wins": 0})
                        item["games"] += 1
                        item["wins"] += 1 if won else 0

                for index, hero1 in enumerate(sorted(set(heroes))):
                    for hero2 in sorted(set(heroes))[index + 1:]:
                        key = (patch_key, hero1, hero2)
                        item = synergy.setdefault(key, {"games": 0, "wins": 0, "order_total": 0, "order_games": 0})
                        item["games"] += 1
                        item["wins"] += 1 if won else 0
                        orders = [pick_orders.get(hero1), pick_orders.get(hero2)]
                        orders = [value for value in orders if value is not None]
                        if orders:
                            item["order_total"] += max(orders)
                            item["order_games"] += 1

    conn.executemany(
        """
        INSERT INTO draft_samples (
          match_id, radiant_heroes, dire_heroes, radiant_win,
          radiant_team_id, dire_team_id, patch, league_id, start_time, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        draft_rows,
    )
    conn.executemany(
        """
        INSERT INTO hero_counter_matrix (
          hero_id, opponent_hero_id, win_rate, games, counter_score, patch, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                hero_id,
                opponent_hero_id,
                percent(item["wins"], item["games"]),
                item["games"],
                round((percent(item["wins"], item["games"]) or 50) - (percent(hero_totals.get((patch_key, hero_id), {}).get("wins"), hero_totals.get((patch_key, hero_id), {}).get("games")) or 50), 2),
                patch_key,
                timestamp,
            )
            for (patch_key, hero_id, opponent_hero_id), item in counter.items()
        ],
    )
    conn.executemany(
        """
        INSERT INTO hero_synergy_matrix (
          hero1_id, hero2_id, win_rate, games, synergy_score, avg_pick_order, patch, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                hero1,
                hero2,
                percent(item["wins"], item["games"]),
                item["games"],
                round((percent(item["wins"], item["games"]) or 50) - (((percent(hero_totals.get((patch_key, hero1), {}).get("wins"), hero_totals.get((patch_key, hero1), {}).get("games")) or 50) + (percent(hero_totals.get((patch_key, hero2), {}).get("wins"), hero_totals.get((patch_key, hero2), {}).get("games")) or 50)) / 2), 2),
                round(item["order_total"] / item["order_games"], 1) if item["order_games"] else None,
                patch_key,
                timestamp,
            )
            for (patch_key, hero1, hero2), item in synergy.items()
        ],
    )
    conn.executemany(
        """
        INSERT INTO team_hero_pool (
          team_id, hero_id, picks, wins, win_rate, recent_picks, recent_win_rate,
          confidence, patch, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                team_id,
                hero_id,
                item["picks"],
                item["wins"],
                percent(item["wins"], item["picks"]),
                item["recent_picks"],
                percent(item["recent_wins"], item["recent_picks"]),
                round(min(1.0, item["picks"] / 12.0), 3),
                patch_key,
                timestamp,
            )
            for (patch_key, team_id, hero_id), item in team_pool.items()
        ],
    )
    conn.commit()
    summary = {
        "draft_samples": len(draft_rows),
        "hero_counter_matrix": conn.execute("SELECT COUNT(*) FROM hero_counter_matrix").fetchone()[0],
        "hero_synergy_matrix": len(synergy),
        "team_hero_pool": len(team_pool),
    }
    conn.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def sync(args):
    conn = connect(args.db)
    init_db(conn)
    client = OpenDotaClient(BASE_URL, args.api_key, args.request_delay, max_retries=args.max_retries)
    summary = {}

    try:
        summary["heroes"] = sync_heroes(conn, client)
        summary["hero_stats"] = sync_hero_stats(conn, client)
        summary["teams"] = sync_teams(conn, client, args.team_limit)

        for team_id in args.team_id:
            summary[f"team_{team_id}_players"] = sync_team_players(conn, client, team_id)

        for account_id in args.player_id:
            summary[f"player_{account_id}_heroes"] = sync_player_heroes(conn, client, account_id)
    finally:
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def active_team_ids(conn, limit, active_days=None, min_rating=0):
    params = []
    filters = ["team_id IS NOT NULL", "COALESCE(name, '') != ''"]
    if active_days:
        filters.append("COALESCE(last_match_time, 0) >= ?")
        params.append(now() - active_days * 86400)
    if min_rating:
        filters.append("COALESCE(rating, 0) >= ?")
        params.append(min_rating)
    params.append(limit)

    rows = conn.execute(
        f"""
        SELECT team_id
        FROM teams
        WHERE {" AND ".join(filters)}
        ORDER BY
          COALESCE(last_match_time, 0) DESC,
          COALESCE(rating, 0) DESC,
          COALESCE(wins, 0) DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [row["team_id"] for row in rows]


def current_player_ids(conn, team_ids):
    if not team_ids:
        return []
    placeholders = ",".join("?" for _ in team_ids)
    rows = conn.execute(
        f"""
        SELECT DISTINCT account_id
        FROM team_players
        WHERE is_current_team_member = 1
          AND team_id IN ({placeholders})
        ORDER BY account_id
        """,
        team_ids,
    ).fetchall()
    return [row["account_id"] for row in rows]


def player_hero_count(conn, account_id):
    return conn.execute(
        "SELECT COUNT(*) FROM player_heroes WHERE account_id = ?",
        (account_id,),
    ).fetchone()[0]


def all_hero_ids(conn):
    rows = conn.execute("SELECT hero_id FROM heroes ORDER BY hero_id").fetchall()
    return [row["hero_id"] for row in rows]


def cached_raw_exists(relative_path):
    return (RAW_DIR / relative_path).is_file()


def sync_active(args):
    conn = connect(args.db)
    init_db(conn)
    client = OpenDotaClient(BASE_URL, args.api_key, args.request_delay, max_retries=args.max_retries)
    summary = {"failures": 0}

    try:
        try:
            summary["heroes"] = sync_heroes(conn, client)
        except FetchError as error:
            summary["heroes_error"] = str(error)
            log_sync(conn, "/heroes", "failed", str(error))

        try:
            summary["hero_stats"] = sync_hero_stats(conn, client)
        except FetchError as error:
            summary["hero_stats_error"] = str(error)
            log_sync(conn, "/heroStats", "failed", str(error))

        try:
            summary["teams"] = sync_teams(conn, client, None)
        except FetchError as error:
            summary["teams_error"] = str(error)
            log_sync(conn, "/teams", "failed", str(error))

        team_ids = active_team_ids(conn, args.active_team_limit, args.active_days, args.min_rating)
        summary["active_team_limit"] = len(team_ids)
        summary["team_players"] = 0
        summary["team_players_failed"] = 0

        for index, team_id in enumerate(team_ids, start=1):
            print(f"[{index}/{len(team_ids)}] syncing current players for team {team_id}", flush=True)
            try:
                summary["team_players"] += sync_team_players(
                    conn,
                    client,
                    team_id,
                    current_only=True,
                    replace_team=True,
                )
            except FetchError as error:
                summary["team_players_failed"] += 1
                log_sync(conn, f"/teams/{team_id}/players", "failed", str(error))
                print(f"failed current players for team {team_id}: {error}", flush=True)

        if args.sync_player_heroes:
            account_ids = current_player_ids(conn, team_ids)
            summary["player_accounts"] = len(account_ids)
            summary["player_heroes"] = 0
            summary["player_heroes_skipped"] = 0
            summary["player_heroes_failed"] = 0
            for index, account_id in enumerate(account_ids, start=1):
                if not args.refresh_player_heroes and player_hero_count(conn, account_id):
                    summary["player_heroes_skipped"] += 1
                    print(f"[{index}/{len(account_ids)}] skipping cached hero pool for player {account_id}", flush=True)
                    continue
                print(f"[{index}/{len(account_ids)}] syncing hero pool for player {account_id}", flush=True)
                try:
                    summary["player_heroes"] += sync_player_heroes(conn, client, account_id)
                except FetchError as error:
                    summary["player_heroes_failed"] += 1
                    log_sync(conn, f"/players/{account_id}/heroes", "failed", str(error))
                    print(f"failed hero pool for player {account_id}: {error}", flush=True)

        if args.sync_team_matches:
            summary["team_matches"] = 0
            summary["team_matches_failed"] = 0
            match_ids = set()
            for index, team_id in enumerate(team_ids, start=1):
                print(f"[{index}/{len(team_ids)}] syncing matches for team {team_id}", flush=True)
                try:
                    matches = fetch_team_matches(client, team_id)
                    summary["team_matches"] += 1
                    for match in matches[: args.match_limit_per_team]:
                        match_id = match.get("match_id")
                        if match_id is not None:
                            match_ids.add(match_id)
                except FetchError as error:
                    summary["team_matches_failed"] += 1
                    log_sync(conn, f"/teams/{team_id}/matches", "failed", str(error))
                    print(f"failed matches for team {team_id}: {error}", flush=True)

            if args.match_limit_per_team:
                summary["matches"] = 0
                summary["matches_skipped"] = 0
                summary["matches_failed"] = 0
                ordered_match_ids = sorted(match_ids, reverse=True)
                for index, match_id in enumerate(ordered_match_ids, start=1):
                    cache_path = f"matches/{match_id}.json"
                    if cached_raw_exists(cache_path):
                        summary["matches_skipped"] += 1
                        continue
                    print(f"[{index}/{len(ordered_match_ids)}] syncing match {match_id}", flush=True)
                    try:
                        fetch_match(client, match_id)
                        summary["matches"] += 1
                    except FetchError as error:
                        summary["matches_failed"] += 1
                        log_sync(conn, f"/matches/{match_id}", "failed", str(error))
                        print(f"failed match {match_id}: {error}", flush=True)

        if args.sync_hero_matchups:
            hero_ids = all_hero_ids(conn)
            summary["hero_matchups"] = 0
            summary["hero_matchups_skipped"] = 0
            summary["hero_matchups_failed"] = 0
            for index, hero_id in enumerate(hero_ids, start=1):
                cache_path = f"hero_matchups/{hero_id}.json"
                if not args.refresh_raw and cached_raw_exists(cache_path):
                    summary["hero_matchups_skipped"] += 1
                    continue
                print(f"[{index}/{len(hero_ids)}] syncing hero matchups for hero {hero_id}", flush=True)
                try:
                    fetch_hero_matchups(client, hero_id)
                    summary["hero_matchups"] += 1
                except FetchError as error:
                    summary["hero_matchups_failed"] += 1
                    log_sync(conn, f"/heroes/{hero_id}/matchups", "failed", str(error))
                    print(f"failed hero matchups for hero {hero_id}: {error}", flush=True)

    finally:
        summary["failures"] = len(client.failures)
        conn.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))


def show_counts(args):
    conn = connect(args.db)
    init_db(conn)
    tables = [
        "heroes",
        "hero_stats",
        "teams",
        "team_players",
        "player_heroes",
        "draft_samples",
        "hero_counter_matrix",
        "hero_synergy_matrix",
        "team_hero_pool",
        "sync_log",
    ]
    counts = {}
    for table in tables:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    conn.close()
    print(json.dumps(counts, ensure_ascii=False, indent=2))


def as_dict(row):
    return dict(row) if row else None


def percent(part, total):
    if part is None or not total:
        return None
    return round(part * 100.0 / total, 2)


def clamp(value, low=0.0, high=100.0):
    return max(low, min(high, value))


def adjusted_rate(rate, games, prior=50.0, strength=8.0):
    if rate is None:
        return None
    games = games or 0
    return round((rate * games + prior * strength) / (games + strength), 2)


def translate_roles(roles):
    return [ROLE_CN.get(role, role) for role in roles]


def add_hero_display_fields(item):
    roles = json.loads(item.pop("roles_json", "[]") or "[]")
    item["display_name"] = HERO_CN.get(item["hero_id"], item.get("localized_name"))
    item["search_aliases"] = HERO_ALIASES.get(item["hero_id"], [])
    item["search_text"] = " ".join([
        str(item.get("hero_id") or ""),
        item.get("name") or "",
        item.get("localized_name") or "",
        item["display_name"] or "",
        *item["search_aliases"],
    ]).lower()
    item["display_attr"] = ATTR_CN.get(item.get("primary_attr"), item.get("primary_attr"))
    item["display_attack_type"] = ATTACK_CN.get(item.get("attack_type"), item.get("attack_type"))
    item["roles"] = roles
    item["display_roles"] = translate_roles(roles)
    item["attr_order"] = ATTR_ORDER.get(item.get("primary_attr"), 99)
    return item


def list_heroes(conn):
    rows = conn.execute(
        """
        SELECT
          h.hero_id,
          h.name,
          h.localized_name,
          h.primary_attr,
          h.attack_type,
          h.roles_json,
          h.img_url,
          h.icon_url,
          hs.pro_pick,
          hs.pro_win,
          hs.pro_ban,
          hs.pub_pick,
          hs.pub_win
        FROM heroes h
        LEFT JOIN hero_stats hs ON hs.hero_id = h.hero_id
        ORDER BY
          CASE h.primary_attr
            WHEN 'str' THEN 0
            WHEN 'agi' THEN 1
            WHEN 'int' THEN 2
            WHEN 'all' THEN 3
            ELSE 9
          END,
          h.hero_id
        """
    ).fetchall()
    heroes = []
    for row in rows:
        item = as_dict(row)
        item = add_hero_display_fields(item)
        item["pro_win_rate"] = percent(item.get("pro_win"), item.get("pro_pick"))
        item["pub_win_rate"] = percent(item.get("pub_win"), item.get("pub_pick"))
        heroes.append(item)
    return heroes


def list_teams(conn):
    rows = conn.execute(
        """
        SELECT
          t.team_id,
          t.name,
          t.tag,
          t.rating,
          t.wins,
          t.losses,
          t.last_match_time,
          t.logo_url,
          COUNT(tp.account_id) AS player_count,
          SUM(CASE WHEN tp.is_current_team_member = 1 THEN 1 ELSE 0 END) AS current_player_count
        FROM teams t
        LEFT JOIN team_players tp ON tp.team_id = t.team_id
        GROUP BY t.team_id
        ORDER BY
          CASE WHEN SUM(CASE WHEN tp.is_current_team_member = 1 THEN 1 ELSE 0 END) > 0 THEN 0 ELSE 1 END,
          COALESCE(t.last_match_time, 0) DESC,
          COALESCE(t.rating, 0) DESC
        """
    ).fetchall()
    teams = []
    for row in rows:
        item = as_dict(row)
        apply_team_history_aliases(item)
        add_ti_points(item)
        item["win_rate"] = percent(item.get("wins"), (item.get("wins") or 0) + (item.get("losses") or 0))
        teams.append(item)
    return sorted(
        teams,
        key=lambda item: (
            item.get("ti_points") or 0,
            item.get("last_match_time") or 0,
            item.get("rating") or 0,
        ),
        reverse=True,
    )


def raw_teams_by_id():
    path = RAW_DIR / "teams.json"
    if not path.is_file():
        return {}
    try:
        teams = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return {team.get("team_id"): team for team in teams if team.get("team_id") is not None}


def raw_team_players(team_id):
    path = RAW_DIR / "team_players" / f"{team_id}.json"
    if not path.is_file():
        return []
    try:
        players = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return players if isinstance(players, list) else []


def apply_team_history_aliases(team):
    aliases = TEAM_HISTORY_ALIASES.get(team.get("team_id"), [])
    if not aliases:
        return team
    by_id = raw_teams_by_id()
    wins = team.get("wins") or 0
    losses = team.get("losses") or 0
    ratings = [team.get("rating") or 0]
    history_ids = []
    for alias_id in aliases:
        alias = by_id.get(alias_id)
        if not alias:
            continue
        wins += alias.get("wins") or 0
        losses += alias.get("losses") or 0
        ratings.append(alias.get("rating") or 0)
        history_ids.append(alias_id)
    if history_ids:
        team["wins"] = wins
        team["losses"] = losses
        team["rating"] = max(ratings)
        team["history_team_ids"] = history_ids
        team["history_merged"] = True
    return team


def add_ti_points(team):
    team["ti_points"] = TEAM_TI_POINTS.get(team.get("team_id"), 0)
    team["ti_points_source"] = TI_POINTS_SOURCE if team["ti_points"] else None
    return team


def apply_player_history_aliases(player):
    aliases = TEAM_HISTORY_ALIASES.get(player.get("team_id"), [])
    if not aliases:
        return player
    account_id = player.get("account_id")
    added_games = 0
    added_wins = 0
    for alias_id in aliases:
        for raw_player in raw_team_players(alias_id):
            if raw_player.get("account_id") != account_id:
                continue
            added_games += raw_player.get("games_played") or 0
            added_wins += raw_player.get("wins") or 0
    if added_games:
        player["current_team_games_played"] = player.get("games_played")
        player["current_team_wins"] = player.get("wins")
        player["games_played"] = (player.get("games_played") or 0) + added_games
        player["wins"] = (player.get("wins") or 0) + added_wins
        player["history_merged"] = True
    return player


def list_team_players(conn, team_id):
    rows = conn.execute(
        """
        SELECT
          tp.team_id,
          tp.account_id,
          tp.name,
          tp.games_played,
          tp.wins,
          tp.is_current_team_member,
          tpp.position,
          tpp.liquipedia_id,
          tpp.liquipedia_name
        FROM team_players tp
        LEFT JOIN team_player_positions tpp
          ON tpp.team_id = tp.team_id
         AND tpp.account_id = tp.account_id
        WHERE tp.team_id = ?
          AND tp.is_current_team_member = 1
        ORDER BY COALESCE(tpp.position, 99), tp.games_played DESC, tp.wins DESC, tp.account_id
        """,
        (team_id,),
    ).fetchall()
    players = []
    for index, row in enumerate(rows, start=1):
        item = as_dict(row)
        apply_player_history_aliases(item)
        item["win_rate"] = percent(item.get("wins"), item.get("games_played"))
        item["position"] = item.get("position") or (index if index <= 5 else None)
        item["position_source"] = "Liquipedia" if item.get("liquipedia_id") else "估算"
        players.append(item)
    return players


def format_team_match(match):
    is_radiant = bool(match.get("radiant"))
    radiant_win = bool(match.get("radiant_win"))
    won = radiant_win == is_radiant
    return {
        "match_id": match.get("match_id"),
        "start_time": match.get("start_time"),
        "duration": match.get("duration"),
        "league_name": match.get("league_name"),
        "opposing_team_id": match.get("opposing_team_id"),
        "opposing_team_name": match.get("opposing_team_name"),
        "radiant_score": match.get("radiant_score"),
        "dire_score": match.get("dire_score"),
        "side": "天辉" if is_radiant else "夜魇",
        "result": "胜" if won else "负",
        "has_detail": cached_raw_exists(f"matches/{match.get('match_id')}.json"),
    }


def load_cached_match(match_id):
    path = RAW_DIR / "matches" / f"{match_id}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def player_gold_at(player, minute=10):
    timeline = player.get("gold_t") or []
    if len(timeline) > minute:
        return timeline[minute]
    return None


def format_match_player(conn, player):
    hero_id = player.get("hero_id")
    hero = hero_display(conn, hero_id)
    main_items = [item_display(player.get(f"item_{index}")) for index in range(6)]
    backpack_items = [item_display(player.get(f"backpack_{index}")) for index in range(3)]
    return {
        "account_id": player.get("account_id"),
        "name": player.get("name") or player.get("personaname") or "Unknown",
        "hero_id": hero_id,
        "hero_name": hero["hero_name"],
        "hero_icon_url": hero["icon_url"],
        "hero_img_url": hero["img_url"],
        "is_radiant": bool(player.get("player_slot", 0) < 128),
        "kills": player.get("kills"),
        "deaths": player.get("deaths"),
        "assists": player.get("assists"),
        "gold_per_min": player.get("gold_per_min"),
        "xp_per_min": player.get("xp_per_min"),
        "net_worth": player.get("net_worth"),
        "last_hits": player.get("last_hits"),
        "denies": player.get("denies"),
        "level": player.get("level"),
        "gold_10": player_gold_at(player, 10),
        "items": [item for item in main_items if item],
        "backpack": [item for item in backpack_items if item],
        "neutral_item": item_display(player.get("item_neutral")),
    }


def format_pick_ban(conn, item):
    hero_id = item.get("hero_id")
    hero = hero_display(conn, hero_id)
    team_value = item.get("team")
    order = item.get("order")
    return {
        "hero_id": hero_id,
        "hero_name": hero["hero_name"],
        "hero_icon_url": hero["icon_url"],
        "hero_img_url": hero["img_url"],
        "is_pick": bool(item.get("is_pick")),
        "team": team_value,
        "side": "天辉" if team_value == 0 else "夜魇" if team_value == 1 else None,
        "order": order,
        "display_order": order + 1 if order is not None else None,
    }


def format_match_detail(conn, match):
    players = [format_match_player(conn, player) for player in match.get("players") or []]
    radiant_players = [player for player in players if player["is_radiant"]]
    dire_players = [player for player in players if not player["is_radiant"]]
    radiant_gold_10 = sum(player.get("gold_10") or 0 for player in radiant_players)
    dire_gold_10 = sum(player.get("gold_10") or 0 for player in dire_players)
    league = match.get("league") or {}
    return {
        "match_id": match.get("match_id"),
        "start_time": match.get("start_time"),
        "duration": match.get("duration"),
        "patch": match.get("patch"),
        "radiant_win": bool(match.get("radiant_win")),
        "radiant_team_id": match.get("radiant_team_id"),
        "dire_team_id": match.get("dire_team_id"),
        "radiant_name": match.get("radiant_name") or "Radiant",
        "dire_name": match.get("dire_name") or "Dire",
        "radiant_score": match.get("radiant_score"),
        "dire_score": match.get("dire_score"),
        "league_name": match.get("league_name") or league.get("name"),
        "radiant_gold_adv": match.get("radiant_gold_adv") or [],
        "radiant_xp_adv": match.get("radiant_xp_adv") or [],
        "radiant_gold_10": radiant_gold_10 or None,
        "dire_gold_10": dire_gold_10 or None,
        "gold_10_diff": (radiant_gold_10 - dire_gold_10) if radiant_gold_10 or dire_gold_10 else None,
        "players": {
            "radiant": radiant_players,
            "dire": dire_players,
        },
        "picks_bans": [format_pick_ban(conn, item) for item in match.get("picks_bans") or []],
    }


def match_detail(conn, client, match_id):
    match = load_cached_match(match_id)
    live_error = None
    if match is None:
        try:
            match = fetch_match(client, match_id)
        except FetchError as error:
            live_error = str(error)
            log_sync(conn, f"/matches/{match_id}", "failed", str(error))
            match = load_cached_match(match_id)
    if match is None:
        return None
    payload = format_match_detail(conn, match)
    payload["live_error"] = live_error
    return payload


def item_image_url(item_key):
    if not item_key:
        return None
    return f"{CDN_BASE}/apps/dota2/images/dota_react/items/{item_key}.png"


def load_items_by_id():
    global ITEMS_BY_ID
    if ITEMS_BY_ID is not None:
        return ITEMS_BY_ID
    items = {}
    if ITEMS_FILE.is_file():
        try:
            raw = json.loads(ITEMS_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raw = {}
        for key, item in raw.items():
            item_id = item.get("id")
            if item_id:
                items[item_id] = {
                    "item_id": item_id,
                    "key": key,
                    "name": item.get("dname") or key.replace("_", " "),
                    "image_url": item_image_url(key),
                }
    ITEMS_BY_ID = items
    return ITEMS_BY_ID


def item_display(item_id):
    if not item_id:
        return None
    return load_items_by_id().get(item_id) or {
        "item_id": item_id,
        "key": str(item_id),
        "name": f"Item {item_id}",
        "image_url": None,
    }


def format_purchase_log(player, limit=80):
    purchases = []
    for item in player.get("purchase_log") or []:
        key = item.get("key")
        if not key:
            continue
        purchases.append({
            "time": item.get("time"),
            "key": key,
            "name": key.replace("_", " "),
            "image_url": item_image_url(key),
        })
    return sorted(purchases, key=lambda item: item.get("time") or 0)[:limit]


def collect_ward_logs(match):
    wards = []
    for player in match.get("players") or []:
        is_radiant = player.get("player_slot", 0) < 128
        side = "天辉" if is_radiant else "夜魇"
        side_key = "radiant" if is_radiant else "dire"
        name = player.get("name") or player.get("personaname") or "Unknown"
        for kind, label, duration in [("obs_log", "侦查守卫", 360), ("sen_log", "岗哨守卫", 420)]:
            for ward in player.get(kind) or []:
                placed_at = ward.get("time") or 0
                wards.append({
                    "time": placed_at,
                    "expires_at": placed_at + duration,
                    "side": side,
                    "side_key": side_key,
                    "type": label,
                    "player": name,
                    "x": ward.get("x"),
                    "y": ward.get("y"),
                })
    return sorted(wards, key=lambda item: item.get("time") or 0)


def match_player_summaries(conn, match):
    hero_rows = conn.execute("SELECT hero_id, name, localized_name FROM heroes").fetchall()
    names_by_id = {row["hero_id"]: HERO_CN.get(row["hero_id"], row["localized_name"]) for row in hero_rows}
    keys_by_id = {row["hero_id"]: row["name"] for row in hero_rows}
    players = []
    for slot, player in enumerate(match.get("players") or []):
        hero_id = player.get("hero_id")
        players.append({
            "slot": slot,
            "name": player.get("name") or player.get("personaname") or f"Player {slot + 1}",
            "hero_id": hero_id,
            "hero_name": names_by_id.get(hero_id, f"Hero {hero_id}"),
            "hero_key": keys_by_id.get(hero_id),
            "side": "天辉" if slot < 5 else "夜魇",
        })
    return players


def teamfight_kill_events(match, fight, players):
    player_by_hero_key = {player["hero_key"]: player for player in players if player.get("hero_key")}
    events = []
    start = fight.get("start") or 0
    end = fight.get("end") or start
    for killer_slot, player in enumerate(match.get("players") or []):
        killer = players[killer_slot] if killer_slot < len(players) else None
        if not killer:
            continue
        for kill in player.get("kills_log") or []:
            killed_at = kill.get("time")
            if killed_at is None or killed_at < start or killed_at > end:
                continue
            victim = player_by_hero_key.get(kill.get("key"))
            if not victim:
                continue
            events.append({
                "time": killed_at,
                "killer_slot": killer["slot"],
                "victim_slot": victim["slot"],
                "killer": killer["name"],
                "killer_hero": killer["hero_name"],
                "victim": victim["name"],
                "victim_hero": victim["hero_name"],
            })
    return sorted(events, key=lambda item: item["time"])


def teamfight_death_positions(teamfight, kill_events=None):
    kill_events = kill_events or []
    events_by_victim = {}
    for event in kill_events:
        events_by_victim.setdefault(event["victim_slot"], []).append(event)
    positions = []
    for slot, player in enumerate(teamfight.get("players") or []):
        for x, ys in (player.get("deaths_pos") or {}).items():
            for y, count in (ys or {}).items():
                events = events_by_victim.get(slot, [])
                positions.append({
                    "slot": slot,
                    "x": int(x),
                    "y": int(y),
                    "count": count,
                    "events": events,
                })
    return positions


def format_teamfights(conn, match):
    fights = []
    players = match_player_summaries(conn, match)
    for index, fight in enumerate(match.get("teamfights") or [], start=1):
        radiant_deaths = 0
        dire_deaths = 0
        radiant_damage = 0
        dire_damage = 0
        for slot, player in enumerate(fight.get("players") or []):
            is_radiant = slot < 5
            if is_radiant:
                radiant_deaths += player.get("deaths") or 0
                radiant_damage += player.get("damage") or 0
            else:
                dire_deaths += player.get("deaths") or 0
                dire_damage += player.get("damage") or 0
        kill_events = teamfight_kill_events(match, fight, players)
        fights.append({
            "index": index,
            "start": fight.get("start"),
            "end": fight.get("end"),
            "radiant_deaths": radiant_deaths,
            "dire_deaths": dire_deaths,
            "radiant_damage": radiant_damage,
            "dire_damage": dire_damage,
            "kills": kill_events,
            "death_positions": teamfight_death_positions(fight, kill_events),
        })
    return fights


def team_draft_components(conn, team_id, heroes, enemy_heroes):
    pair_rates = []
    for index, hero1 in enumerate(sorted(heroes)):
        for hero2 in sorted(heroes)[index + 1:]:
            if team_id:
                pair = synergy_rate(conn, team_id, hero1, hero2)
                if pair and pair.get("win_rate") is not None:
                    pair_rates.append(pair["win_rate"])
    matchup_rates = []
    for hero_id in heroes:
        for enemy_id in enemy_heroes:
            item = local_matchup_rate(conn, hero_id, enemy_id)
            if item and item.get("win_rate") is not None:
                matchup_rates.append(item["win_rate"])
    high_rates = [high_bracket_win_rate(conn, hero_id) for hero_id in heroes]
    high_rates = [value for value in high_rates if value is not None]
    return {
        "synergy": round(sum(pair_rates) / len(pair_rates), 2) if pair_rates else None,
        "synergy_samples": len(pair_rates),
        "matchup": round(sum(matchup_rates) / len(matchup_rates), 2) if matchup_rates else None,
        "matchup_samples": len(matchup_rates),
        "high_bracket": round(sum(high_rates) / len(high_rates), 2) if high_rates else None,
        "high_bracket_samples": len(high_rates),
    }


def side_draft_score(components):
    weights = {"synergy": 0.35, "matchup": 0.45, "high_bracket": 0.20}
    total = 0
    used = 0
    for key, weight in weights.items():
        value = components.get(key)
        if value is None:
            continue
        total += value * weight
        used += weight
    return round(total / used, 2) if used else None


def draft_review(conn, match):
    radiant_heroes = [player.get("hero_id") for player in match.get("players") or [] if player.get("player_slot", 0) < 128 and player.get("hero_id")]
    dire_heroes = [player.get("hero_id") for player in match.get("players") or [] if player.get("player_slot", 0) >= 128 and player.get("hero_id")]
    radiant_components = team_draft_components(conn, match.get("radiant_team_id"), radiant_heroes, dire_heroes)
    dire_components = team_draft_components(conn, match.get("dire_team_id"), dire_heroes, radiant_heroes)
    radiant_score = side_draft_score(radiant_components)
    dire_score = side_draft_score(dire_components)
    radiant_win = bool(match.get("radiant_win"))
    loser_side = "夜魇" if radiant_win else "天辉"
    winner_score = radiant_score if radiant_win else dire_score
    loser_score = dire_score if radiant_win else radiant_score
    diff = None if winner_score is None or loser_score is None else round(winner_score - loser_score, 2)
    if diff is None:
        verdict = "样本不足，暂不判断阵容责任。"
        level = "unknown"
    elif diff >= 8:
        verdict = f"{loser_side}赛前阵容信号明显落后，输局与阵容关系偏大。"
        level = "high"
    elif diff >= 3:
        verdict = f"{loser_side}阵容信号略弱，阵容可能是中等影响因素。"
        level = "medium"
    else:
        verdict = f"{loser_side}阵容信号差距不大，更可能由对线、执行或团战处理决定。"
        level = "low"
    return {
        "radiant": {"score": radiant_score, "components": radiant_components},
        "dire": {"score": dire_score, "components": dire_components},
        "weights": {"synergy": 0.35, "matchup": 0.45, "high_bracket": 0.20},
        "diff_for_winner": diff,
        "level": level,
        "verdict": verdict,
    }


def match_review(conn, client, match_id):
    detail = match_detail(conn, client, match_id)
    match = load_cached_match(match_id)
    if detail is None or match is None:
        return None
    review_players = []
    for player in match.get("players") or []:
        base = format_match_player(conn, player)
        base["purchase_log"] = format_purchase_log(player)
        review_players.append(base)
    return {
        **detail,
        "players": {
            "radiant": [player for player in review_players if player["is_radiant"]],
            "dire": [player for player in review_players if not player["is_radiant"]],
        },
        "timeline": {
            "duration": match.get("duration"),
            "radiant_gold_adv": match.get("radiant_gold_adv") or [],
            "radiant_xp_adv": match.get("radiant_xp_adv") or [],
        },
        "teamfights": format_teamfights(conn, match),
        "wards": collect_ward_logs(match),
        "draft_review": draft_review(conn, match),
    }


def list_team_detail(conn, client, team_id, page=1, page_size=12):
    team = conn.execute(
        """
        SELECT team_id, name, tag, rating, wins, losses, last_match_time, logo_url
        FROM teams
        WHERE team_id = ?
        """,
        (team_id,),
    ).fetchone()
    if not team:
        return None
    team = as_dict(team)
    apply_team_history_aliases(team)
    add_ti_points(team)
    team["win_rate"] = percent(team.get("wins"), (team.get("wins") or 0) + (team.get("losses") or 0))

    live_error = None
    try:
        matches = fetch_team_matches(client, team_id)
    except FetchError as error:
        live_error = str(error)
        cache_path = RAW_DIR / "team_matches" / f"{team_id}.json"
        matches = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else []

    page = max(1, page)
    page_size = min(max(1, page_size), 50)
    total = len(matches)
    start = (page - 1) * page_size
    end = start + page_size
    return {
        "team": team,
        "players": list_team_players(conn, team_id),
        "matches": [format_team_match(match) for match in matches[start:end]],
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total": total,
            "pages": (total + page_size - 1) // page_size if total else 0,
        },
        "live_error": live_error,
    }


def list_player_heroes(conn, account_id):
    rows = conn.execute(
        """
        SELECT
          ph.account_id,
          ph.hero_id,
          h.name,
          h.localized_name,
          h.primary_attr,
          h.attack_type,
          h.roles_json,
          h.icon_url,
          h.img_url,
          ph.games,
          ph.win,
          ph.with_games,
          ph.with_win,
          ph.against_games,
          ph.against_win,
          COALESCE(SUM(pmh.games), 0) AS match_games,
          COALESCE(SUM(pmh.wins), 0) AS match_wins,
          MAX(pmh.last_match_time) AS match_last_time
        FROM player_heroes ph
        LEFT JOIN heroes h ON h.hero_id = ph.hero_id
        LEFT JOIN player_match_heroes pmh
          ON pmh.account_id = ph.account_id
         AND pmh.hero_id = ph.hero_id
        WHERE ph.account_id = ?
        GROUP BY ph.account_id, ph.hero_id
        ORDER BY ph.games DESC
        """,
        (account_id,),
    ).fetchall()
    heroes = []
    for row in rows:
        item = as_dict(row)
        item = add_hero_display_fields(item)
        item["win_rate"] = percent(item.get("win"), item.get("games"))
        item["match_win_rate"] = percent(item.get("match_wins"), item.get("match_games"))
        heroes.append(item)
    return sorted(heroes, key=lambda item: (item.get("match_games") or 0, item.get("games") or 0), reverse=True)


def hero_name(conn, hero_id):
    row = conn.execute("SELECT hero_id, localized_name FROM heroes WHERE hero_id = ?", (hero_id,)).fetchone()
    if not row:
        return f"Hero {hero_id}"
    return HERO_CN.get(row["hero_id"], row["localized_name"])


def hero_display(conn, hero_id):
    row = conn.execute(
        "SELECT hero_id, localized_name, icon_url, img_url FROM heroes WHERE hero_id = ?",
        (hero_id,),
    ).fetchone()
    if not row:
        return {"hero_id": hero_id, "hero_name": f"Hero {hero_id}", "icon_url": None, "img_url": None}
    return {
        "hero_id": row["hero_id"],
        "hero_name": HERO_CN.get(row["hero_id"], row["localized_name"]),
        "icon_url": row["icon_url"],
        "img_url": row["img_url"],
    }


def team_synergy(conn, team_id, min_games=2, limit=20):
    rows = conn.execute(
        """
        SELECT hero1_id, hero2_id, games, wins
        FROM team_hero_pairs
        WHERE team_id = ?
          AND games >= ?
        ORDER BY (wins * 1.0 / games) DESC, games DESC
        LIMIT ?
        """,
        (team_id, min_games, limit),
    ).fetchall()
    return [
        {
            "hero1_id": row["hero1_id"],
            "hero1_name": hero_name(conn, row["hero1_id"]),
            "hero2_id": row["hero2_id"],
            "hero2_name": hero_name(conn, row["hero2_id"]),
            "games": row["games"],
            "wins": row["wins"],
            "win_rate": percent(row["wins"], row["games"]),
        }
        for row in rows
    ]


def hero_counters(conn, hero_id, min_games=2, limit=20):
    rows = conn.execute(
        """
        SELECT hero_id, opponent_hero_id, games, wins
        FROM hero_vs_hero
        WHERE hero_id = ?
          AND games >= ?
        ORDER BY (wins * 1.0 / games) ASC, games DESC
        LIMIT ?
        """,
        (hero_id, min_games, limit),
    ).fetchall()
    return [
        {
            "hero_id": row["hero_id"],
            "hero_name": hero_name(conn, row["hero_id"]),
            "opponent_hero_id": row["opponent_hero_id"],
            "opponent_hero_name": hero_name(conn, row["opponent_hero_id"]),
            "games": row["games"],
            "wins": row["wins"],
            "win_rate": percent(row["wins"], row["games"]),
        }
        for row in rows
    ]


def high_bracket_win_rate(conn, hero_id):
    row = conn.execute("SELECT raw_json FROM hero_stats WHERE hero_id = ?", (hero_id,)).fetchone()
    if not row:
        return None
    try:
        raw = json.loads(row["raw_json"])
    except json.JSONDecodeError:
        return None
    return percent(raw.get("8_win"), raw.get("8_pick"))


def player_proficiency_score(conn, team_id, hero_id, account_id=None):
    params = [hero_id]
    account_filter = ""
    if account_id:
        account_filter = "AND tp.account_id = ?"
        params.append(account_id)
    elif team_id:
        account_filter = "AND tp.team_id = ?"
        params.append(team_id)
    else:
        return {"score": None, "match_win_rate": None, "career_win_rate": None, "samples": 0}

    rows = conn.execute(
        f"""
        SELECT
          tp.account_id,
          COALESCE(SUM(pmh.games), 0) AS match_games,
          COALESCE(SUM(pmh.wins), 0) AS match_wins,
          COALESCE(ph.games, 0) AS career_games,
          COALESCE(ph.win, 0) AS career_wins
        FROM team_players tp
        LEFT JOIN player_match_heroes pmh
          ON pmh.account_id = tp.account_id
         AND pmh.hero_id = ?
        LEFT JOIN player_heroes ph
          ON ph.account_id = tp.account_id
         AND ph.hero_id = ?
        WHERE tp.is_current_team_member = 1
          {account_filter}
        GROUP BY tp.account_id, ph.games, ph.win
        """,
        [hero_id, *params],
    ).fetchall()

    best = {"score": None, "match_win_rate": None, "career_win_rate": None, "samples": 0}
    for row in rows:
        match_wr = percent(row["match_wins"], row["match_games"])
        career_wr = percent(row["career_wins"], row["career_games"])
        if match_wr is None and career_wr is None:
            continue
        score_parts = []
        if match_wr is not None:
            score_parts.append((match_wr, 0.7))
        if career_wr is not None:
            score_parts.append((career_wr, 0.3))
        total_weight = sum(weight for _, weight in score_parts)
        score = sum(value * weight for value, weight in score_parts) / total_weight
        if best["score"] is None or score > best["score"]:
            best = {
                "score": round(score, 2),
                "match_win_rate": match_wr,
                "career_win_rate": career_wr,
                "samples": (row["match_games"] or 0) + (row["career_games"] or 0),
            }
    return best


def local_matchup_rate(conn, hero_id, opponent_hero_id, patch="all"):
    row = conn.execute(
        """
        SELECT games, win_rate, counter_score
        FROM hero_counter_matrix
        WHERE hero_id = ?
          AND opponent_hero_id = ?
          AND patch = ?
        """,
        (hero_id, opponent_hero_id, patch or "all"),
    ).fetchone()
    if row:
        return {
            "hero_id": hero_id,
            "opponent_hero_id": opponent_hero_id,
            "games": row["games"],
            "wins": None,
            "win_rate": row["win_rate"],
            "counter_score": row["counter_score"],
        }

    row = conn.execute(
        """
        SELECT games, wins
        FROM hero_vs_hero
        WHERE hero_id = ?
          AND opponent_hero_id = ?
        """,
        (hero_id, opponent_hero_id),
    ).fetchone()
    if not row:
        return None
    return {
        "hero_id": hero_id,
        "opponent_hero_id": opponent_hero_id,
        "games": row["games"],
        "wins": row["wins"],
        "win_rate": percent(row["wins"], row["games"]),
    }


def team_side(match, team_id):
    if match.get("radiant_team_id") == team_id:
        return True
    if match.get("dire_team_id") == team_id:
        return False
    return None


def match_league_name(match):
    league = match.get("league") or {}
    return match.get("league_name") or league.get("name") or "未知赛事"


def match_pick_orders(match, is_radiant):
    team_value = 0 if is_radiant else 1
    orders = {}
    for item in sorted(match.get("picks_bans") or [], key=lambda value: value.get("order") or 0):
        if not item.get("is_pick") or item.get("team") != team_value:
            continue
        hero_id = item.get("hero_id")
        order = item.get("order")
        if hero_id is not None and order is not None:
            orders[hero_id] = order + 1
    return orders


def team_analysis(conn, team_id, patch=None, league=None):
    players = list_team_players(conn, team_id)
    current_accounts = {player["account_id"] for player in players}
    names = {player["account_id"]: player.get("name") for player in players}
    positions = {player["account_id"]: player.get("position") for player in players}
    synergies = {}
    player_usage = {}
    patch_options = {}
    league_options = {}
    matches_used = 0

    for _, match in iter_match_files_newest_first():
        is_radiant = team_side(match, team_id)
        if is_radiant is None:
            continue
        side_players = [
            player for player in match.get("players") or []
            if (player.get("player_slot", 0) < 128) == is_radiant
            and player.get("account_id") in current_accounts
        ]
        side_accounts = {player.get("account_id") for player in side_players}
        if not current_accounts.issubset(side_accounts):
            continue

        match_patch = match.get("patch")
        league_name = match_league_name(match)
        if match_patch is not None:
            patch_options[str(match_patch)] = patch_options.get(str(match_patch), 0) + 1
        if league_name:
            league_options[league_name] = league_options.get(league_name, 0) + 1
        if patch and str(match_patch) != str(patch):
            continue
        if league and league_name != league:
            continue

        matches_used += 1
        won = bool(match.get("radiant_win")) == is_radiant
        pick_orders = match_pick_orders(match, is_radiant)
        side_heroes = sorted({player.get("hero_id") for player in side_players if player.get("hero_id") is not None})

        for index, hero1 in enumerate(side_heroes):
            for hero2 in side_heroes[index + 1:]:
                key = (hero1, hero2)
                item = synergies.setdefault(key, {"games": 0, "wins": 0, "order_total": 0, "order_games": 0})
                item["games"] += 1
                item["wins"] += 1 if won else 0
                orders = [pick_orders.get(hero1), pick_orders.get(hero2)]
                orders = [value for value in orders if value is not None]
                if orders:
                    item["order_total"] += max(orders)
                    item["order_games"] += 1

        for player in side_players:
            account_id = player.get("account_id")
            hero_id = player.get("hero_id")
            if account_id is None or hero_id is None:
                continue
            account = player_usage.setdefault(account_id, {})
            item = account.setdefault(hero_id, {"games": 0, "wins": 0, "last_match_time": 0, "order_total": 0, "order_games": 0})
            item["games"] += 1
            item["wins"] += 1 if won else 0
            item["last_match_time"] = max(item["last_match_time"], match.get("start_time") or 0)
            if hero_id in pick_orders:
                item["order_total"] += pick_orders[hero_id]
                item["order_games"] += 1

    synergy_rows = []
    for (hero1, hero2), item in synergies.items():
        hero1_display = hero_display(conn, hero1)
        hero2_display = hero_display(conn, hero2)
        avg_order = round(item["order_total"] / item["order_games"], 1) if item["order_games"] else None
        synergy_rows.append({
            "hero1": hero1_display,
            "hero2": hero2_display,
            "games": item["games"],
            "wins": item["wins"],
            "win_rate": percent(item["wins"], item["games"]),
            "avg_pick_order": avg_order,
        })

    player_rows = []
    for player in players:
        account_id = player["account_id"]
        heroes = []
        for hero_id, item in player_usage.get(account_id, {}).items():
            avg_order = round(item["order_total"] / item["order_games"], 1) if item["order_games"] else None
            heroes.append({
                **hero_display(conn, hero_id),
                "games": item["games"],
                "wins": item["wins"],
                "win_rate": percent(item["wins"], item["games"]),
                "last_match_time": item["last_match_time"] or None,
                "avg_pick_order": avg_order,
            })
        player_rows.append({
            "account_id": account_id,
            "name": names.get(account_id),
            "position": positions.get(account_id),
            "heroes": sorted(heroes, key=lambda item: (item["games"], item.get("last_match_time") or 0), reverse=True)[:8],
        })

    return {
        "team_id": team_id,
        "matches_used": matches_used,
        "filters": {
            "patches": [
                {"value": key, "label": patch_names().get(int(key), f"Patch {key}"), "matches": value}
                for key, value in sorted(patch_options.items(), key=lambda item: int(item[0]), reverse=True)
            ],
            "leagues": [
                {"value": key, "label": key, "matches": value}
                for key, value in sorted(league_options.items(), key=lambda item: item[1], reverse=True)
            ][:20],
        },
        "synergies": sorted(
            synergy_rows,
            key=lambda item: (
                -item["games"],
                -(item["win_rate"] or 0),
                item["avg_pick_order"] if item["avg_pick_order"] is not None else 99,
            ),
        )[:24],
        "players": player_rows,
    }


def team_combo_matches(conn, team_id, hero1_id, hero2_id, patch=None, league=None, limit=30):
    players = list_team_players(conn, team_id)
    current_accounts = {player["account_id"] for player in players}
    rows = []
    for _, match in iter_match_files_newest_first():
        is_radiant = team_side(match, team_id)
        if is_radiant is None:
            continue
        side_players = [
            player for player in match.get("players") or []
            if (player.get("player_slot", 0) < 128) == is_radiant
            and player.get("account_id") in current_accounts
        ]
        side_accounts = {player.get("account_id") for player in side_players}
        if not current_accounts.issubset(side_accounts):
            continue
        match_patch = match.get("patch")
        league_name = match_league_name(match)
        if patch and str(match_patch) != str(patch):
            continue
        if league and league_name != league:
            continue
        side_heroes = {player.get("hero_id") for player in side_players}
        if hero1_id not in side_heroes or hero2_id not in side_heroes:
            continue
        formatted = format_team_match({
            "match_id": match.get("match_id"),
            "start_time": match.get("start_time"),
            "duration": match.get("duration"),
            "league_name": league_name,
            "opposing_team_id": match.get("dire_team_id") if is_radiant else match.get("radiant_team_id"),
            "opposing_team_name": match.get("dire_name") if is_radiant else match.get("radiant_name"),
            "radiant_score": match.get("radiant_score"),
            "dire_score": match.get("dire_score"),
            "radiant": is_radiant,
            "radiant_win": match.get("radiant_win"),
        })
        formatted["patch"] = match_patch
        formatted["patch_name"] = patch_names().get(match_patch, f"Patch {match_patch}") if match_patch else None
        rows.append(formatted)
        if len(rows) >= limit:
            break
    return {
        "team_id": team_id,
        "hero1": hero_display(conn, hero1_id),
        "hero2": hero_display(conn, hero2_id),
        "matches": rows,
    }


def synergy_rate(conn, team_id, hero_id, ally_hero_id, patch="all"):
    hero1, hero2 = sorted([hero_id, ally_hero_id])
    row = None
    if team_id:
        row = conn.execute(
            """
            SELECT games, wins
            FROM team_hero_pairs
            WHERE team_id = ?
              AND hero1_id = ?
              AND hero2_id = ?
            """,
            (team_id, hero1, hero2),
        ).fetchone()
    if row:
        return {
            "hero_id": hero_id,
            "ally_hero_id": ally_hero_id,
            "games": row["games"],
            "wins": row["wins"],
            "win_rate": percent(row["wins"], row["games"]),
            "source": "team",
        }

    row = conn.execute(
        """
        SELECT games, win_rate, synergy_score, avg_pick_order
        FROM hero_synergy_matrix
        WHERE hero1_id = ?
          AND hero2_id = ?
          AND patch = ?
        """,
        (hero1, hero2, patch or "all"),
    ).fetchone()
    if not row:
        return None
    return {
        "hero_id": hero_id,
        "ally_hero_id": ally_hero_id,
        "games": row["games"],
        "wins": None,
        "win_rate": row["win_rate"],
        "synergy_score": row["synergy_score"],
        "avg_pick_order": row["avg_pick_order"],
        "source": "global",
    }


def average_hero_gold_10_delta(hero_id, opponent_hero_id):
    item = hero_laning_map(hero_id).get(opponent_hero_id)
    if not item:
        return {"games": 0, "avg_gold_10_delta": None, "score": None}
    avg = round(item["total"] / item["games"], 1)
    return {"games": item["games"], "avg_gold_10_delta": avg, "score": round(clamp(50 + avg / 50), 2)}


def hero_laning_map(hero_id):
    return build_hero_laning_maps().get(hero_id, {})


def build_hero_laning_maps():
    if HERO_LANING_CACHE["items"]:
        return HERO_LANING_CACHE["items"]
    signature = match_files_signature()
    if HERO_LANING_CACHE["signature"] == signature:
        return HERO_LANING_CACHE["items"]

    results = {}
    for _, match in iter_match_files_newest_first():
        players = []
        for player in match.get("players") or []:
            hero_id = player.get("hero_id")
            gold_10 = player_gold_at(player, 10)
            if hero_id is None or gold_10 is None:
                continue
            players.append({
                "hero_id": hero_id,
                "gold_10": gold_10,
                "is_radiant": player.get("player_slot", 0) < 128,
            })
        for player in players:
            hero_results = results.setdefault(player["hero_id"], {})
            for opponent in players:
                if opponent["is_radiant"] == player["is_radiant"]:
                    continue
                item = hero_results.setdefault(opponent["hero_id"], {"games": 0, "total": 0})
                item["games"] += 1
                item["total"] += player["gold_10"] - opponent["gold_10"]
    HERO_LANING_CACHE["signature"] = signature
    HERO_LANING_CACHE["items"] = results
    return results


def parse_id_list(query, key):
    values = []
    for raw in query.get(key) or []:
        for part in raw.split(","):
            part = part.strip()
            if part:
                values.append(int(part))
    return values


def hero_candidate_ids(conn, excluded=None):
    excluded = set(excluded or [])
    rows = conn.execute("SELECT hero_id FROM heroes ORDER BY hero_id").fetchall()
    return [row["hero_id"] for row in rows if row["hero_id"] not in excluded]


def hero_roles(conn, hero_id):
    row = conn.execute("SELECT roles_json FROM heroes WHERE hero_id = ?", (hero_id,)).fetchone()
    if not row:
        return []
    try:
        return json.loads(row["roles_json"] or "[]")
    except json.JSONDecodeError:
        return []


def hero_pool_score(conn, team_id, hero_id, patch="all"):
    if not team_id:
        return {"score": None, "picks": 0, "win_rate": None, "recent_picks": 0, "recent_win_rate": None, "confidence": 0}
    row = conn.execute(
        """
        SELECT picks, wins, win_rate, recent_picks, recent_win_rate, confidence
        FROM team_hero_pool
        WHERE team_id = ?
          AND hero_id = ?
          AND patch = ?
        """,
        (team_id, hero_id, patch or "all"),
    ).fetchone()
    if not row and patch != "all":
        row = conn.execute(
            """
            SELECT picks, wins, win_rate, recent_picks, recent_win_rate, confidence
            FROM team_hero_pool
            WHERE team_id = ?
              AND hero_id = ?
              AND patch = 'all'
            """,
            (team_id, hero_id),
        ).fetchone()
    if not row:
        return {"score": None, "picks": 0, "win_rate": None, "recent_picks": 0, "recent_win_rate": None, "confidence": 0}
    recent = row["recent_win_rate"] if row["recent_win_rate"] is not None else row["win_rate"]
    score = adjusted_rate(row["win_rate"], row["picks"])
    if recent is not None:
        score = round(score * 0.65 + adjusted_rate(recent, row["recent_picks"]) * 0.35, 2)
    return {
        "score": score,
        "picks": row["picks"],
        "win_rate": row["win_rate"],
        "recent_picks": row["recent_picks"],
        "recent_win_rate": row["recent_win_rate"],
        "confidence": row["confidence"],
    }


def meta_strength(conn, hero_id):
    return adjusted_rate(high_bracket_win_rate(conn, hero_id), 50) or 50


def role_fit_score(conn, hero_id, ally_hero_ids):
    owned_roles = set()
    for ally_id in ally_hero_ids:
        owned_roles.update(hero_roles(conn, ally_id))
    roles = set(hero_roles(conn, hero_id))
    if not roles:
        return 50
    needs = {"Disabler", "Initiator", "Support", "Durable", "Nuker", "Pusher"} - owned_roles
    overlap = len(roles & needs)
    return clamp(50 + overlap * 8 + (6 if "Carry" not in owned_roles and "Carry" in roles else 0))


def flexibility_score(conn, hero_id):
    roles = hero_roles(conn, hero_id)
    return clamp(42 + len(roles) * 7)


def average_counter_score(items):
    values = [item.get("counter_score") for item in items if item and item.get("counter_score") is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def weighted_score(components, weights):
    total = 0
    used_weight = 0
    breakdown = []
    for key, value in components.items():
        weight = weights[key]
        contribution = None
        if value is not None:
            contribution = round(value * weight, 2)
            total += value * weight
            used_weight += weight
        breakdown.append({
            "key": key,
            "label": {
                "proficiency": "战队/选手熟练度",
                "high_bracket": "冠绝以上胜率",
                "matchup": "对敌方已选对抗",
                "laning_10": "10分钟经济对位",
                "synergy": "己方组合协同",
            }.get(key, key),
            "weight": weight,
            "value": value,
            "contribution": contribution,
        })
    return round(total / used_weight, 2) if used_weight else None, breakdown


def pick_rule_score(conn, team_id, hero_id, ally_hero_ids=None, enemy_hero_ids=None, patch="all"):
    ally_hero_ids = ally_hero_ids or []
    enemy_hero_ids = enemy_hero_ids or []
    weights = {
        "meta_strength": 0.20,
        "team_comfort": 0.20,
        "synergy": 0.20,
        "counter_enemy": 0.20,
        "countered_penalty": 0.15,
        "role_fit": 0.15,
        "flexibility": 0.10,
    }
    team_pool = hero_pool_score(conn, team_id, hero_id, patch)
    synergy_items = [synergy_rate(conn, team_id, hero_id, ally_id, patch) for ally_id in ally_hero_ids]
    synergy_items = [item for item in synergy_items if item and item.get("win_rate") is not None]
    synergy_values = [50 + (item.get("synergy_score") or 0) for item in synergy_items]
    counter_items = [local_matchup_rate(conn, hero_id, enemy_id, patch) for enemy_id in enemy_hero_ids]
    reverse_counter_items = [local_matchup_rate(conn, enemy_id, hero_id, patch) for enemy_id in enemy_hero_ids]
    counter_score = average_counter_score(counter_items)
    countered_score = average_counter_score(reverse_counter_items)
    components = {
        "meta_strength": meta_strength(conn, hero_id),
        "team_comfort": team_pool["score"] if team_pool["score"] is not None else 44,
        "synergy": round(sum(synergy_values) / len(synergy_values), 2) if synergy_values else 50,
        "counter_enemy": 50 + counter_score if counter_score is not None else 50,
        "countered_penalty": 50 - countered_score if countered_score is not None else 50,
        "role_fit": role_fit_score(conn, hero_id, ally_hero_ids),
        "flexibility": flexibility_score(conn, hero_id),
    }
    score, breakdown = weighted_score(components, weights)
    labels = {
        "meta_strength": "版本强度",
        "team_comfort": "队伍熟练度",
        "synergy": "己方协同",
        "counter_enemy": "克制敌方",
        "countered_penalty": "被克制风险",
        "role_fit": "阵容补位",
        "flexibility": "摇摆弹性",
    }
    for item in breakdown:
        item["label"] = labels.get(item["key"], item["label"])

    return {
        "team_id": team_id,
        "hero_id": hero_id,
        "hero_name": hero_name(conn, hero_id),
        **hero_display(conn, hero_id),
        "score": score,
        "weights": weights,
        "components": components,
        "breakdown": breakdown,
        "details": {
            "team_pool": team_pool,
            "counter_enemy": counter_items,
            "countered_by_enemy": reverse_counter_items,
            "synergy": synergy_items,
        },
    }


def ban_rule_score(conn, own_team_id, opponent_team_id, hero_id, own_picks=None, enemy_picks=None, patch="all"):
    own_picks = own_picks or []
    enemy_picks = enemy_picks or []
    weights = {
        "opponent_comfort": 0.25,
        "opponent_recent_pick_rate": 0.15,
        "synergy_with_enemy": 0.20,
        "counter_own_picks": 0.20,
        "meta_strength": 0.15,
        "own_need": 0.15,
    }
    opponent_pool = hero_pool_score(conn, opponent_team_id, hero_id, patch)
    own_pool = hero_pool_score(conn, own_team_id, hero_id, patch)
    enemy_synergy = [synergy_rate(conn, opponent_team_id, hero_id, ally_id, patch) for ally_id in enemy_picks]
    enemy_synergy = [item for item in enemy_synergy if item and item.get("win_rate") is not None]
    own_counters = [local_matchup_rate(conn, hero_id, own_id, patch) for own_id in own_picks]
    enemy_synergy_values = [50 + (item.get("synergy_score") or 0) for item in enemy_synergy]
    counter_own = average_counter_score(own_counters)
    recent_rate = opponent_pool["recent_win_rate"] if opponent_pool["recent_win_rate"] is not None else opponent_pool["win_rate"]
    recent_score = adjusted_rate(recent_rate, opponent_pool["recent_picks"]) if recent_rate is not None else None
    components = {
        "opponent_comfort": opponent_pool["score"],
        "opponent_recent_pick_rate": recent_score,
        "synergy_with_enemy": round(sum(enemy_synergy_values) / len(enemy_synergy_values), 2) if enemy_synergy_values else None,
        "counter_own_picks": 50 + counter_own if counter_own is not None else None,
        "meta_strength": meta_strength(conn, hero_id),
        "own_need": 100 - own_pool["score"] if own_pool["score"] is not None else 50,
    }
    score, breakdown = weighted_score(components, weights)
    labels = {
        "opponent_comfort": "对手熟练度",
        "opponent_recent_pick_rate": "对手近期使用",
        "synergy_with_enemy": "敌方协同",
        "counter_own_picks": "克制己方",
        "meta_strength": "版本强度",
        "own_need": "己方需求惩罚",
    }
    for item in breakdown:
        item["label"] = labels.get(item["key"], item["label"])
    return {
        "hero_id": hero_id,
        "hero_name": hero_name(conn, hero_id),
        **hero_display(conn, hero_id),
        "score": score,
        "weights": weights,
        "components": components,
        "breakdown": breakdown,
        "details": {
            "opponent_pool": opponent_pool,
            "own_pool": own_pool,
            "enemy_synergy": enemy_synergy,
            "counter_own": own_counters,
        },
    }


def draft_score(conn, team_id, hero_id, ally_hero_ids=None, enemy_hero_ids=None, account_id=None):
    ally_hero_ids = ally_hero_ids or []
    enemy_hero_ids = enemy_hero_ids or []
    if not hero_id:
        excluded = set(ally_hero_ids + enemy_hero_ids)
        return draft_recommendations(conn, team_id, ally_hero_ids, enemy_hero_ids, account_id, excluded=excluded)
    return pick_rule_score(conn, team_id, hero_id, ally_hero_ids, enemy_hero_ids)


def draft_recommendations(conn, team_id, ally_hero_ids=None, enemy_hero_ids=None, account_id=None, excluded=None, limit=12):
    ally_hero_ids = ally_hero_ids or []
    enemy_hero_ids = enemy_hero_ids or []
    excluded = set(excluded or [])
    picks = []
    bans = []

    for hero_id in hero_candidate_ids(conn, excluded):
        item = pick_rule_score(conn, team_id, hero_id, ally_hero_ids, enemy_hero_ids)
        if item["score"] is not None:
            picks.append(item)

    for hero_id in hero_candidate_ids(conn, excluded):
        bans.append(ban_rule_score(conn, team_id, None, hero_id, ally_hero_ids, enemy_hero_ids))

    picks = sorted(picks, key=lambda item: item["score"], reverse=True)[:limit]
    bans = sorted(bans, key=lambda item: item["score"], reverse=True)[:limit]
    return {
        "team_id": team_id,
        "account_id": account_id,
        "ally_hero_ids": ally_hero_ids,
        "enemy_hero_ids": enemy_hero_ids,
        "recommendations": picks,
        "ban_recommendations": bans,
    }


BP_TURN_SEQUENCE = (
    # Current Captain's Mode: 7 bans / 5 picks per team.
    # First-pick side: bans 3-2-2, picks 1-3-1.
    # Second-pick side: bans 4-1-2, picks 1-3-1.
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "ban", "side": "second"},
    {"action": "pick", "side": "first"},
    {"action": "pick", "side": "second"},
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "ban", "side": "first"},
    {"action": "pick", "side": "second"},
    {"action": "pick", "side": "first"},
    {"action": "pick", "side": "second"},
    {"action": "pick", "side": "first"},
    {"action": "pick", "side": "second"},
    {"action": "pick", "side": "first"},
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "ban", "side": "first"},
    {"action": "ban", "side": "second"},
    {"action": "pick", "side": "first"},
    {"action": "pick", "side": "second"},
)

BP_ACTION_SEQUENCE = tuple(item["action"] for item in BP_TURN_SEQUENCE)


def bp_side_for_turn(turn, first_pick_side):
    if turn >= len(BP_TURN_SEQUENCE):
        return None
    second_pick_side = "dire" if first_pick_side == "radiant" else "radiant"
    return first_pick_side if BP_TURN_SEQUENCE[turn]["side"] == "first" else second_pick_side


def bp_state_from_query(query):
    current_turn = int((query.get("current_turn") or ["0"])[0])
    first_pick_side = (query.get("first_pick_side") or ["radiant"])[0]
    return {
        "radiant_picks": parse_id_list(query, "radiant_picks"),
        "dire_picks": parse_id_list(query, "dire_picks"),
        "bans": parse_id_list(query, "bans"),
        "current_turn": current_turn,
        "first_pick_side": first_pick_side,
        "patch": (query.get("patch") or ["all"])[0] or "all",
        "radiant_team_id": int((query.get("radiant_team_id") or ["0"])[0]) or None,
        "dire_team_id": int((query.get("dire_team_id") or ["0"])[0]) or None,
    }


def bp_action_recommendations(conn, state, limit=8):
    turn = state["current_turn"]
    action_type = BP_ACTION_SEQUENCE[turn] if turn < len(BP_ACTION_SEQUENCE) else "done"
    side_to_move = bp_side_for_turn(turn, state["first_pick_side"]) if action_type != "done" else None
    if action_type == "done":
        return {"state": state, "action_type": "done", "side_to_move": None, "recommendations": []}

    radiant_picks = state["radiant_picks"]
    dire_picks = state["dire_picks"]
    banned = state["bans"]
    picked = radiant_picks + dire_picks
    excluded = set(banned + picked)
    acting_team = state["radiant_team_id"] if side_to_move == "radiant" else state["dire_team_id"]
    opponent_team = state["dire_team_id"] if side_to_move == "radiant" else state["radiant_team_id"]
    own_picks = radiant_picks if side_to_move == "radiant" else dire_picks
    enemy_picks = dire_picks if side_to_move == "radiant" else radiant_picks
    rows = []
    for hero_id in hero_candidate_ids(conn, excluded):
        if action_type == "pick":
            if len(own_picks) >= 5:
                continue
            item = pick_rule_score(conn, acting_team, hero_id, own_picks, enemy_picks, state["patch"])
        else:
            item = ban_rule_score(conn, acting_team, opponent_team, hero_id, own_picks, enemy_picks, state["patch"])
        if item.get("score") is not None:
            rows.append(item)

    return {
        "state": state,
        "action_type": action_type,
        "side_to_move": side_to_move,
        "turn_label": f"{turn + 1}/{len(BP_ACTION_SEQUENCE)}",
        "recommendations": sorted(rows, key=lambda item: item["score"], reverse=True)[:limit],
    }


def normalized_component(value, default=50):
    if value is None:
        value = default
    return (float(value) - 50.0) / 10.0


def average_or_default(values, default=50):
    clean = [float(value) for value in values if value is not None]
    return sum(clean) / len(clean) if clean else default


def lineup_meta_score(conn, hero_ids):
    return average_or_default([meta_strength(conn, hero_id) for hero_id in hero_ids])


def lineup_synergy_score(conn, team_id, hero_ids, patch="all"):
    values = []
    for index, hero_id in enumerate(hero_ids):
        for ally_id in hero_ids[index + 1:]:
            item = synergy_rate(conn, team_id, hero_id, ally_id, patch)
            if item and item.get("synergy_score") is not None:
                values.append(50 + item["synergy_score"])
            elif item and item.get("win_rate") is not None:
                values.append(item["win_rate"])
    return average_or_default(values)


def lineup_counter_score(conn, own_hero_ids, enemy_hero_ids, patch="all"):
    values = []
    for hero_id in own_hero_ids:
        for enemy_id in enemy_hero_ids:
            item = local_matchup_rate(conn, hero_id, enemy_id, patch)
            if item and item.get("counter_score") is not None:
                values.append(50 + item["counter_score"])
            elif item and item.get("win_rate") is not None:
                values.append(item["win_rate"])
    return average_or_default(values)


def lineup_team_comfort(conn, team_id, hero_ids, patch="all"):
    return average_or_default([hero_pool_score(conn, team_id, hero_id, patch).get("score") for hero_id in hero_ids])


def draft_winrate_predictor():
    """缓存加载 joblib BP 胜率模型，避免每次 API 请求重复读模型文件。"""
    global _DRAFT_WINRATE_PREDICTOR
    if _DRAFT_WINRATE_PREDICTOR is None:
        _DRAFT_WINRATE_PREDICTOR = DraftWinratePredictor()
    return _DRAFT_WINRATE_PREDICTOR


def draft_winrate_model(conn, state):
    """基于 artifacts/draft_winrate_model.joblib 做阵容胜率推理。"""
    predictor = draft_winrate_predictor()
    payload = predictor.predict(
        state["radiant_picks"],
        state["dire_picks"],
        state["radiant_team_id"],
        state["dire_team_id"],
        state["patch"],
    )
    payload["state"] = state
    return payload


def hero_matchups(conn, hero_id, min_games=2, limit=30):
    rows = conn.execute(
        """
        SELECT opponent_hero_id, games, wins
        FROM hero_vs_hero
        WHERE hero_id = ?
          AND games >= ?
        ORDER BY (wins * 1.0 / games) ASC, games DESC
        LIMIT ?
        """,
        (hero_id, min_games, limit),
    ).fetchall()
    items = []
    lane_map = hero_laning_map(hero_id)
    for row in rows:
        opponent = hero_display(conn, row["opponent_hero_id"])
        lane_raw = lane_map.get(row["opponent_hero_id"])
        lane = {"games": 0, "avg_gold_10_delta": None}
        if lane_raw:
            lane = {
                "games": lane_raw["games"],
                "avg_gold_10_delta": round(lane_raw["total"] / lane_raw["games"], 1),
            }
        items.append({
            "hero_id": hero_id,
            "hero_name": hero_name(conn, hero_id),
            "opponent_hero_id": row["opponent_hero_id"],
            "opponent_hero_name": opponent["hero_name"],
            "opponent_hero_icon_url": opponent["icon_url"],
            "opponent_hero_img_url": opponent["img_url"],
            "opponent_search_aliases": HERO_ALIASES.get(row["opponent_hero_id"], []),
            "opponent_search_text": " ".join([
                str(row["opponent_hero_id"]),
                opponent["hero_name"],
                *HERO_ALIASES.get(row["opponent_hero_id"], []),
            ]).lower(),
            "games": row["games"],
            "wins": row["wins"],
            "win_rate": percent(row["wins"], row["games"]),
            "avg_gold_10_delta": lane.get("avg_gold_10_delta"),
            "lane_games": lane.get("games"),
        })
    return items


def match_side_hero_displays(conn, match, is_radiant):
    heroes = []
    for player in match.get("players") or []:
        if (player.get("player_slot", 0) < 128) != is_radiant:
            continue
        hero_id = player.get("hero_id")
        if hero_id:
            heroes.append(hero_display(conn, hero_id))
    return heroes


def hero_recent_matches(conn, hero_id, limit=12):
    rows = []
    for _, match in iter_match_files_newest_first():
        hero_player = None
        for player in match.get("players") or []:
            if player.get("hero_id") == hero_id:
                hero_player = player
                break
        if not hero_player:
            continue
        is_radiant = hero_player.get("player_slot", 0) < 128
        radiant_win = bool(match.get("radiant_win"))
        league_name = match_league_name(match)
        patch = match.get("patch")
        rows.append({
            "match_id": match.get("match_id"),
            "start_time": match.get("start_time"),
            "league_name": league_name,
            "patch": patch,
            "patch_name": patch_names().get(patch, f"Patch {patch}") if patch else None,
            "radiant_name": match.get("radiant_name"),
            "dire_name": match.get("dire_name"),
            "radiant_score": match.get("radiant_score"),
            "dire_score": match.get("dire_score"),
            "radiant_win": radiant_win,
            "picked_by": match.get("radiant_name") if is_radiant else match.get("dire_name"),
            "picked_by_side": "天辉" if is_radiant else "夜魇",
            "picked_by_player": hero_player.get("name") or hero_player.get("personaname") or "Unknown",
            "result": "胜" if radiant_win == is_radiant else "负",
            "radiant_picks": match_side_hero_displays(conn, match, True),
            "dire_picks": match_side_hero_displays(conn, match, False),
        })
        if len(rows) >= limit:
            break
    return rows


def parse_positions(query, key, default):
    raw = (query.get(key) or [default])[0]
    return [int(part) for part in str(raw).split(",") if part.strip().isdigit()]


def position_map(conn):
    rows = conn.execute(
        "SELECT team_id, account_id, position FROM team_player_positions"
    ).fetchall()
    return {(row["team_id"], row["account_id"]): row["position"] for row in rows}


def side_position_heroes(match, team_id, is_radiant, positions, positions_by_account):
    heroes = []
    for player in match.get("players") or []:
        if (player.get("player_slot", 0) < 128) != is_radiant:
            continue
        account_id = player.get("account_id")
        position = positions_by_account.get((team_id, account_id))
        if position in positions and player.get("hero_id"):
            heroes.append(player.get("hero_id"))
    return tuple(sorted(heroes))


def side_position_hero_lookup(match, team_id, is_radiant, positions_by_account):
    heroes = {}
    for player in match.get("players") or []:
        if (player.get("player_slot", 0) < 128) != is_radiant:
            continue
        account_id = player.get("account_id")
        position = positions_by_account.get((team_id, account_id))
        hero_id = player.get("hero_id")
        if position and hero_id:
            heroes[position] = hero_id
    return heroes


def requested_lane_tuple(position_heroes):
    values = []
    for position in sorted(position_heroes):
        hero_id = position_heroes[position]
        if hero_id:
            values.append((position, hero_id))
    return tuple(values)


def lane_tuple_matches(actual, requested):
    return all(actual.get(position) == hero_id for position, hero_id in requested)


def lane_combo_from_positions(actual, positions):
    heroes = []
    for position in positions:
        hero_id = actual.get(position)
        if not hero_id:
            return None
        heroes.append(hero_id)
    return tuple(heroes)


def lane_combo_matchup(conn, lane_a_heroes=None, lane_b_heroes=None, limit=24):
    lane_a_heroes = lane_a_heroes or {}
    lane_b_heroes = lane_b_heroes or {}
    requested_a = requested_lane_tuple(lane_a_heroes)
    requested_b = requested_lane_tuple(lane_b_heroes)
    positions_by_account = position_map(conn)
    aggregate = {}

    for _, match in iter_match_files_newest_first():
        radiant_team_id = match.get("radiant_team_id")
        dire_team_id = match.get("dire_team_id")
        if not radiant_team_id or not dire_team_id:
            continue
        radiant_win = bool(match.get("radiant_win"))
        radiant = side_position_hero_lookup(match, radiant_team_id, True, positions_by_account)
        dire = side_position_hero_lookup(match, dire_team_id, False, positions_by_account)
        sides = [
            (radiant, dire, radiant_win),
            (dire, radiant, not radiant_win),
        ]
        for lane_a_side, lane_b_side, lane_a_won in sides:
            if not lane_tuple_matches(lane_a_side, requested_a):
                continue
            if not lane_tuple_matches(lane_b_side, requested_b):
                continue
            lane_a_combo = lane_combo_from_positions(lane_a_side, [1, 5])
            lane_b_combo = lane_combo_from_positions(lane_b_side, [3, 4])
            if not lane_a_combo or not lane_b_combo:
                continue
            key = (lane_a_combo, lane_b_combo)
            item = aggregate.setdefault(key, {"games": 0, "wins": 0})
            item["games"] += 1
            item["wins"] += 1 if lane_a_won else 0

    rows = []
    for (lane_a_combo, lane_b_combo), item in aggregate.items():
        rows.append({
            "lane_a_positions": [1, 5],
            "lane_b_positions": [3, 4],
            "lane_a_heroes": [hero_display(conn, hero_id) for hero_id in lane_a_combo],
            "lane_b_heroes": [hero_display(conn, hero_id) for hero_id in lane_b_combo],
            "games": item["games"],
            "wins": item["wins"],
            "win_rate": percent(item["wins"], item["games"]),
        })
    return sorted(rows, key=lambda item: (item["games"], item["win_rate"] or 0), reverse=True)[:limit]


def combo_matchup_board(conn, ally_positions=None, enemy_positions=None, limit=24):
    ally_positions = ally_positions or [1, 5]
    enemy_positions = enemy_positions or [3, 4]
    positions_by_account = position_map(conn)
    aggregate = {}
    for _, match in iter_match_files_newest_first():
        radiant_team_id = match.get("radiant_team_id")
        dire_team_id = match.get("dire_team_id")
        if not radiant_team_id or not dire_team_id:
            continue
        radiant_win = bool(match.get("radiant_win"))
        sides = [
            (radiant_team_id, True, dire_team_id, False, radiant_win),
            (dire_team_id, False, radiant_team_id, True, not radiant_win),
        ]
        for team_id, is_radiant, enemy_team_id, enemy_is_radiant, won in sides:
            ally = side_position_heroes(match, team_id, is_radiant, ally_positions, positions_by_account)
            enemy = side_position_heroes(match, enemy_team_id, enemy_is_radiant, enemy_positions, positions_by_account)
            if len(ally) != len(ally_positions) or len(enemy) != len(enemy_positions):
                continue
            key = (ally, enemy)
            item = aggregate.setdefault(key, {"games": 0, "wins": 0})
            item["games"] += 1
            item["wins"] += 1 if won else 0

    rows = []
    for (ally, enemy), item in aggregate.items():
        rows.append({
            "ally_positions": ally_positions,
            "enemy_positions": enemy_positions,
            "ally_heroes": [hero_display(conn, hero_id) for hero_id in ally],
            "enemy_heroes": [hero_display(conn, hero_id) for hero_id in enemy],
            "games": item["games"],
            "wins": item["wins"],
            "win_rate": percent(item["wins"], item["games"]),
        })
    return sorted(rows, key=lambda item: (item["games"], item["win_rate"] or 0), reverse=True)[:limit]


def matchup_board(conn, lane_a_heroes=None, lane_b_heroes=None):
    lane_combo = lane_combo_matchup(conn, lane_a_heroes, lane_b_heroes)
    total_games = sum(item["games"] for item in lane_combo)
    total_wins = sum(item["wins"] for item in lane_combo)
    return {
        "lane_combo": lane_combo,
        "summary": {
            "games": total_games,
            "wins": total_wins,
            "win_rate": percent(total_wins, total_games),
        },
    }


def summary(conn):
    tables = ["heroes", "hero_stats", "teams", "team_players", "player_heroes"]
    counts = {}
    for table in tables:
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    last_sync = conn.execute(
        """
        SELECT endpoint, status, message, created_at
        FROM sync_log
        ORDER BY id DESC
        LIMIT 6
        """
    ).fetchall()
    counts["last_sync"] = [as_dict(row) for row in last_sync]
    counts["version_summary"] = get_meta(conn, "version_summary", None)
    return counts


class KnowledgeBaseHandler(BaseHTTPRequestHandler):
    db_path = DEFAULT_DB
    web_dir = WEB_DIR

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/"):
            self.handle_api(parsed)
        else:
            self.handle_static(parsed.path)

    def handle_api(self, parsed):
        query = urllib.parse.parse_qs(parsed.query)
        conn = connect(self.db_path)
        init_db(conn)
        try:
            if parsed.path == "/api/summary":
                payload = summary(conn)
            elif parsed.path == "/api/heroes":
                payload = list_heroes(conn)
            elif parsed.path == "/api/teams":
                payload = list_teams(conn)
            elif parsed.path == "/api/team-players":
                team_id = int((query.get("team_id") or ["0"])[0])
                payload = list_team_players(conn, team_id)
            elif parsed.path == "/api/team-detail":
                team_id = int((query.get("team_id") or ["0"])[0])
                page = int((query.get("page") or ["1"])[0])
                page_size = int((query.get("page_size") or ["12"])[0])
                client = OpenDotaClient(BASE_URL, request_delay=1.0, max_retries=2)
                payload = list_team_detail(conn, client, team_id, page, page_size)
                if payload is None:
                    self.send_json({"error": "team not found"}, 404)
                    return
            elif parsed.path == "/api/match-detail":
                match_id = int((query.get("match_id") or ["0"])[0])
                client = OpenDotaClient(BASE_URL, request_delay=1.0, max_retries=2)
                payload = match_detail(conn, client, match_id)
                if payload is None:
                    self.send_json({"error": "match not found"}, 404)
                    return
            elif parsed.path == "/api/match-review":
                match_id = int((query.get("match_id") or ["0"])[0])
                client = OpenDotaClient(BASE_URL, request_delay=1.0, max_retries=2)
                payload = match_review(conn, client, match_id)
                if payload is None:
                    self.send_json({"error": "match not found"}, 404)
                    return
            elif parsed.path == "/api/player-heroes":
                account_id = int((query.get("account_id") or ["0"])[0])
                payload = list_player_heroes(conn, account_id)
            elif parsed.path == "/api/team-synergy":
                team_id = int((query.get("team_id") or ["0"])[0])
                min_games = int((query.get("min_games") or ["2"])[0])
                payload = team_synergy(conn, team_id, min_games)
            elif parsed.path == "/api/team-analysis":
                team_id = int((query.get("team_id") or ["0"])[0])
                patch = (query.get("patch") or [None])[0] or None
                league = (query.get("league") or [None])[0] or None
                payload = team_analysis(conn, team_id, patch, league)
            elif parsed.path == "/api/team-combo-matches":
                team_id = int((query.get("team_id") or ["0"])[0])
                hero1_id = int((query.get("hero1_id") or ["0"])[0])
                hero2_id = int((query.get("hero2_id") or ["0"])[0])
                patch = (query.get("patch") or [None])[0] or None
                league = (query.get("league") or [None])[0] or None
                payload = team_combo_matches(conn, team_id, hero1_id, hero2_id, patch, league)
            elif parsed.path == "/api/hero-counters":
                hero_id = int((query.get("hero_id") or ["0"])[0])
                min_games = int((query.get("min_games") or ["2"])[0])
                payload = hero_counters(conn, hero_id, min_games)
            elif parsed.path == "/api/hero-matchups":
                hero_id = int((query.get("hero_id") or ["0"])[0])
                min_games = int((query.get("min_games") or ["2"])[0])
                payload = hero_matchups(conn, hero_id, min_games)
            elif parsed.path == "/api/hero-recent-matches":
                hero_id = int((query.get("hero_id") or ["0"])[0])
                limit = int((query.get("limit") or ["12"])[0])
                payload = hero_recent_matches(conn, hero_id, limit)
            elif parsed.path == "/api/matchup-board":
                lane_a_heroes = {
                    1: int(query["lane_a_pos1"][0]) if (query.get("lane_a_pos1") or [""])[0] else None,
                    5: int(query["lane_a_pos5"][0]) if (query.get("lane_a_pos5") or [""])[0] else None,
                }
                lane_b_heroes = {
                    3: int(query["lane_b_pos3"][0]) if (query.get("lane_b_pos3") or [""])[0] else None,
                    4: int(query["lane_b_pos4"][0]) if (query.get("lane_b_pos4") or [""])[0] else None,
                }
                payload = matchup_board(
                    conn,
                    lane_a_heroes,
                    lane_b_heroes,
                )
            elif parsed.path == "/api/draft-score":
                team_id = int((query.get("team_id") or ["0"])[0])
                hero_id = int((query.get("hero_id") or ["0"])[0])
                account_id_value = (query.get("account_id") or [None])[0]
                ally_hero_ids = parse_id_list(query, "ally_hero_ids")
                enemy_hero_ids = parse_id_list(query, "enemy_hero_ids")
                if not hero_id:
                    excluded = set(ally_hero_ids + enemy_hero_ids + parse_id_list(query, "banned_hero_ids"))
                    limit = int((query.get("limit") or ["12"])[0])
                    payload = draft_recommendations(
                        conn,
                        team_id or None,
                        ally_hero_ids,
                        enemy_hero_ids,
                        int(account_id_value) if account_id_value else None,
                        excluded,
                        limit,
                    )
                else:
                    payload = draft_score(
                        conn,
                        team_id or None,
                        hero_id,
                        ally_hero_ids,
                        enemy_hero_ids,
                        int(account_id_value) if account_id_value else None,
                    )
            elif parsed.path == "/api/bp-recommend":
                limit = int((query.get("limit") or ["8"])[0])
                payload = bp_action_recommendations(conn, bp_state_from_query(query), limit)
            elif parsed.path == "/api/draft-winrate":
                payload = draft_winrate_model(conn, bp_state_from_query(query))
            else:
                self.send_json({"error": "not found"}, 404)
                return
        finally:
            conn.close()
        self.send_json(payload)

    def handle_static(self, url_path):
        path = posixpath.normpath(urllib.parse.unquote(url_path)).lstrip("/")
        if not path:
            path = "index.html"

        file_path = (self.web_dir / path).resolve()
        if not str(file_path).startswith(str(self.web_dir.resolve())) or not file_path.is_file():
            self.send_error(404)
            return

        body = file_path.read_bytes()
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def serve(args):
    KnowledgeBaseHandler.db_path = args.db
    KnowledgeBaseHandler.web_dir = Path(args.web_dir).resolve()
    address = (args.host, args.port)
    server = ThreadingHTTPServer(address, KnowledgeBaseHandler)
    print(f"serving http://{args.host}:{args.port}")
    server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description="OpenDota BP local database helper")
    parser.add_argument("--db", default=DEFAULT_DB, help=f"SQLite database path, default: {DEFAULT_DB}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("init-db", help="Create local SQLite tables")

    sync_parser = subparsers.add_parser("sync", help="Sync OpenDota data to SQLite")
    sync_parser.add_argument("--api-key", default=None, help="Optional OpenDota API key")
    sync_parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between requests")
    sync_parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request")
    sync_parser.add_argument("--team-limit", type=int, default=None, help="Only store first N teams")
    sync_parser.add_argument("--team-id", type=int, action="append", default=[], help="Sync players for a team")
    sync_parser.add_argument("--player-id", type=int, action="append", default=[], help="Sync hero records for a player")

    active_parser = subparsers.add_parser("sync-active", help="Sync all teams and active team members")
    active_parser.add_argument("--api-key", default=None, help="Optional OpenDota API key")
    active_parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between requests")
    active_parser.add_argument("--active-team-limit", type=int, default=100, help="Number of active teams to hydrate")
    active_parser.add_argument("--active-days", type=int, default=180, help="Only hydrate teams with matches in the last N days")
    active_parser.add_argument("--min-rating", type=float, default=0, help="Only hydrate teams at or above this rating")
    active_parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request")
    active_parser.add_argument(
        "--sync-player-heroes",
        action="store_true",
        help="Also sync hero pools for current members of active teams",
    )
    active_parser.add_argument(
        "--refresh-player-heroes",
        action="store_true",
        help="Refetch hero pools even when a player already has cached records",
    )
    active_parser.add_argument(
        "--sync-team-matches",
        action="store_true",
        help="Also cache /teams/{team_id}/matches for active teams",
    )
    active_parser.add_argument(
        "--match-limit-per-team",
        type=int,
        default=0,
        help="When syncing team matches, also cache this many full match details per team",
    )
    active_parser.add_argument(
        "--sync-hero-matchups",
        action="store_true",
        help="Also cache /heroes/{hero_id}/matchups for all heroes",
    )
    active_parser.add_argument(
        "--refresh-raw",
        action="store_true",
        help="Refetch optional raw files even when cached",
    )

    xg_parser = subparsers.add_parser("sync-xg", help="Sync XG recent matches and keep only XG opponents")
    xg_parser.add_argument("--api-key", default=None, help="Optional OpenDota API key")
    xg_parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between requests")
    xg_parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request")
    xg_parser.add_argument("--team-id", type=int, default=8261500, help="XG team id")
    xg_parser.add_argument("--months", type=int, default=6, help="Recent match window in months")
    xg_parser.add_argument(
        "--prune-teams",
        action="store_true",
        help="Delete teams that did not play against XG in the selected window",
    )

    roster_parser = subparsers.add_parser("sync-rosters", help="Refresh current rosters and delete teams with too few players")
    roster_parser.add_argument("--api-key", default=None, help="Optional OpenDota API key")
    roster_parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between requests")
    roster_parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request")
    roster_parser.add_argument("--min-players", type=int, default=5, help="Delete teams below this current-player count")

    calibrate_parser = subparsers.add_parser("calibrate-rosters-from-matches", help="Prune oversized current rosters to latest five-player match lineup")
    calibrate_parser.add_argument("--max-players", type=int, default=5, help="Only calibrate teams above this current-player count")
    calibrate_parser.add_argument("--min-overlap", type=int, default=5, help="Minimum overlap between stored current roster and latest match lineup")

    backfill_parser = subparsers.add_parser("backfill-match-details", help="Cache missing full match details from team match lists")
    backfill_parser.add_argument("--api-key", default=None, help="Optional OpenDota API key")
    backfill_parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between requests")
    backfill_parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request")
    backfill_parser.add_argument("--team-id", type=int, action="append", default=[], help="Only backfill selected team ids")
    backfill_parser.add_argument(
        "--refresh-team-matches",
        action="store_true",
        help="Refetch /teams/{team_id}/matches before selecting match details",
    )
    backfill_parser.add_argument(
        "--refresh-matches",
        action="store_true",
        help="Refetch match details even when already cached",
    )
    backfill_parser.add_argument(
        "--per-team-limit",
        type=int,
        default=300,
        help="Use only the newest N matches from each cached team match list; 0 means all",
    )
    backfill_parser.add_argument(
        "--max-matches",
        type=int,
        default=300,
        help="Maximum missing match details to fetch this run; 0 means no cap",
    )

    liquipedia_parser = subparsers.add_parser("sync-liquipedia-rosters", help="Validate current roster positions with Liquipedia")
    liquipedia_parser.add_argument("--request-delay", type=float, default=2.0, help="Seconds between Liquipedia API requests")
    liquipedia_parser.add_argument("--refresh", action="store_true", help="Refetch Liquipedia pages instead of using local cache")
    liquipedia_parser.add_argument("--prune-players", action="store_true", help="Delete OpenDota current members not in Liquipedia active roster")

    subparsers.add_parser("build-match-pools", help="Build player hero pools from cached match details")
    subparsers.add_parser("build-current-roster-analytics", help="Build hero pools and draft metrics for current roster windows")
    subparsers.add_parser("build-bp-matrices", help="Build draft samples and BP counter/synergy matrices")

    subparsers.add_parser("counts", help="Show row counts")

    serve_parser = subparsers.add_parser("serve", help="Serve the local knowledge base")
    serve_parser.add_argument("--host", default="127.0.0.1", help="Host to bind")
    serve_parser.add_argument("--port", type=int, default=8765, help="Port to bind")
    serve_parser.add_argument("--web-dir", default=str(WEB_DIR), help="Static web directory")

    args = parser.parse_args()
    if args.command == "init-db":
        conn = connect(args.db)
        init_db(conn)
        conn.close()
        print(f"initialized {args.db}")
    elif args.command == "sync":
        sync(args)
    elif args.command == "sync-active":
        sync_active(args)
    elif args.command == "sync-xg":
        sync_xg(args)
    elif args.command == "sync-rosters":
        sync_rosters(args)
    elif args.command == "calibrate-rosters-from-matches":
        calibrate_rosters_from_matches(args)
    elif args.command == "backfill-match-details":
        backfill_match_details(args)
    elif args.command == "sync-liquipedia-rosters":
        sync_liquipedia_rosters(args)
    elif args.command == "build-match-pools":
        build_match_hero_pools(args)
    elif args.command == "build-current-roster-analytics":
        build_current_roster_analytics(args)
    elif args.command == "build-bp-matrices":
        build_bp_matrices(args)
    elif args.command == "counts":
        show_counts(args)
    elif args.command == "serve":
        serve(args)


if __name__ == "__main__":
    main()
