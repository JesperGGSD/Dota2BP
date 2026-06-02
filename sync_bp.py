#!/usr/bin/env python3
import argparse
import shlex
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable or "python3"
SERVICE = ROOT / "service.py"


def run_step(label, command, continue_on_error=False):
    pretty = " ".join(shlex.quote(str(part)) for part in command)
    print(f"\n==> {label}\n{pretty}", flush=True)
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode and not continue_on_error:
        raise SystemExit(result.returncode)
    if result.returncode:
        print(f"!! {label} failed with exit code {result.returncode}; continuing.", flush=True)


def service_command(args, *parts):
    return [PYTHON, str(SERVICE), "--db", args.db, *map(str, parts)]


def main():
    parser = argparse.ArgumentParser(description="Sync and prepare the local BP knowledge base.")
    parser.add_argument("--db", default="opendota_bp.db", help="SQLite database path.")
    parser.add_argument("--api-key", default=None, help="Optional OpenDota API key.")
    parser.add_argument("--request-delay", type=float, default=1.0, help="Seconds between OpenDota requests.")
    parser.add_argument("--max-retries", type=int, default=2, help="Retries per OpenDota request.")
    parser.add_argument("--active-team-limit", type=int, default=100, help="Active teams to hydrate.")
    parser.add_argument("--active-days", type=int, default=180, help="Recent activity window for teams.")
    parser.add_argument("--match-limit-per-team", type=int, default=1, help="Full match details to cache per active team.")
    parser.add_argument("--xg-months", type=int, default=6, help="Months of XG matches used for pruning context.")
    parser.add_argument("--liquipedia-delay", type=float, default=2.0, help="Seconds between Liquipedia requests.")
    parser.add_argument("--offline", action="store_true", help="Skip network sync and rebuild local analytics only.")
    parser.add_argument("--skip-liquipedia", action="store_true", help="Skip Liquipedia roster validation.")
    parser.add_argument("--serve", action="store_true", help="Start the local web server after sync.")
    parser.add_argument("--host", default="127.0.0.1", help="Server host when --serve is used.")
    parser.add_argument("--port", type=int, default=8766, help="Server port when --serve is used.")
    args = parser.parse_args()

    run_step("初始化数据库", service_command(args, "init-db"))

    if not args.offline:
        active = service_command(
            args,
            "sync-active",
            "--request-delay", args.request_delay,
            "--max-retries", args.max_retries,
            "--active-team-limit", args.active_team_limit,
            "--active-days", args.active_days,
            "--sync-player-heroes",
            "--sync-team-matches",
            "--match-limit-per-team", args.match_limit_per_team,
            "--sync-hero-matchups",
        )
        if args.api_key:
            active.extend(["--api-key", args.api_key])
        run_step("同步活跃战队、队员、英雄池与基础比赛", active)

        xg = service_command(
            args,
            "sync-xg",
            "--request-delay", args.request_delay,
            "--max-retries", args.max_retries,
            "--months", args.xg_months,
            "--prune-teams",
        )
        if args.api_key:
            xg.extend(["--api-key", args.api_key])
        run_step("同步 XG 近期比赛上下文", xg)

        run_step(
            "刷新战队当前成员",
            service_command(
                args,
                "sync-rosters",
                "--request-delay", args.request_delay,
                "--max-retries", args.max_retries,
                "--min-players", 5,
            ),
        )

        if not args.skip_liquipedia:
            run_step(
                "校验队员位置",
                service_command(args, "sync-liquipedia-rosters", "--request-delay", args.liquipedia_delay, "--prune-players"),
                continue_on_error=True,
            )

    run_step("按比赛校准当前阵容", service_command(args, "calibrate-rosters-from-matches"))
    run_step("构建当前阵容英雄池与组合数据", service_command(args, "build-current-roster-analytics"))
    run_step("构建 BP 样本、克制矩阵与协同矩阵", service_command(args, "build-bp-matrices"))
    run_step("输出数据表数量", service_command(args, "counts"))

    if args.serve:
        run_step("启动本地服务", service_command(args, "serve", "--host", args.host, "--port", args.port))


if __name__ == "__main__":
    main()
