"""Rebuild wpl.db from the Cricsheet JSON files in data/. Run: python build_db.py"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Franchises that changed their name are stored under the current one.
TEAM_RENAMES = {"Royal Challengers Bangalore": "Royal Challengers Bengaluru"}

SCHEMA = """
CREATE TABLE teams (team_id INTEGER, team_name TEXT);
CREATE TABLE players (player_id TEXT, player_name TEXT);
CREATE TABLE matches (match_id INTEGER, tournament TEXT, season TEXT, match_number REAL,
    match_date TEXT, venue TEXT, team1 TEXT, team2 TEXT, winner TEXT, toss_winner TEXT,
    toss_decision TEXT);
CREATE TABLE match_players (match_id INTEGER, player_id TEXT, team TEXT);
CREATE TABLE balls (ball_id INTEGER, batter TEXT, bowler TEXT, non_striker TEXT,
    runs_batter INTEGER, runs_extras INTEGER, runs_total INTEGER, extras_wides REAL,
    extras_byes REAL, "review.by" TEXT, "review.umpire" TEXT, "review.batter" TEXT,
    "review.decision" TEXT, "review.umpires_call" INTEGER, batting_team TEXT, over_number REAL,
    match_id INTEGER, extras_legbyes REAL, extras_noballs REAL, "review.type" TEXT,
    runs_non_boundary INTEGER, batter_id TEXT, bowler_id TEXT, non_striker_id TEXT);
CREATE TABLE wickets (ball_id INTEGER, batter_out TEXT, kind TEXT, bowler TEXT, fielder TEXT,
    team TEXT, over_number REAL, batter_out_id TEXT, bowler_id TEXT, fielder_id TEXT);
"""


def build(files, db_path):
    matches = []
    for f in files:
        text = Path(f).read_text(encoding="utf-8")
        for old, new in TEAM_RENAMES.items():
            text = text.replace(old, new)
        matches.append(json.loads(text))

    # One row per player id. If a name changed between seasons, the latest one wins.
    names = {}
    for match in matches:
        for name, player_id in match["info"]["registry"]["people"].items():
            names[player_id] = name

    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)

    def insert(table, row):
        conn.execute(f"INSERT INTO {table} VALUES ({','.join('?' * len(row))})", row)

    teams = []
    ball_id = 0
    for match_id, match in enumerate(matches, start=1):
        info = match["info"]
        ids = info["registry"]["people"]

        def player(name):
            """Return (database name, player id) for a name used in this match file."""
            player_id = ids.get(name)
            return names.get(player_id, name), player_id

        teams += [t for t in info["teams"] if t not in teams]
        insert("matches", (
            match_id, info["event"]["name"], str(info["season"]),
            info["event"].get("match_number"), info["dates"][0], info["venue"],
            info["teams"][0], info["teams"][1], # A tied match settled by a super over names its winner as "eliminator".
            info["outcome"].get("winner") or info["outcome"].get("eliminator"),
            info["toss"]["winner"], info["toss"]["decision"],
        ))
        for team, squad in info["players"].items():
            for name in squad:
                insert("match_players", (match_id, player(name)[1], team))

        for innings in match["innings"]:
            # Super overs don't count towards career statistics.
            if innings.get("super_over"):
                continue
            for over in innings.get("overs", []):
                for ball in over["deliveries"]:
                    ball_id += 1
                    runs = ball["runs"]
                    extras = ball.get("extras", {})
                    review = ball.get("review", {})
                    batter, batter_id = player(ball["batter"])
                    bowler, bowler_id = player(ball["bowler"])
                    non_striker, non_striker_id = player(ball["non_striker"])
                    insert("balls", (
                        ball_id, batter, bowler, non_striker,
                        runs["batter"], runs["extras"], runs["total"],
                        extras.get("wides"), extras.get("byes"),
                        review.get("by"), review.get("umpire"), review.get("batter"),
                        review.get("decision"), review.get("umpires_call"),
                        innings["team"], over["over"], match_id,
                        extras.get("legbyes"), extras.get("noballs"), review.get("type"),
                        runs.get("non_boundary"), batter_id, bowler_id, non_striker_id,
                    ))
                    for wicket in ball.get("wickets", []):
                        out, out_id = player(wicket["player_out"])
                        # One row per fielder, or a single row when there is none.
                        for fielder in wicket.get("fielders") or [{}]:
                            name = fielder.get("name")
                            fielder_name, fielder_id = player(name) if name else (None, None)
                            insert("wickets", (
                                ball_id, out, wicket["kind"], bowler, fielder_name,
                                innings["team"], over["over"], out_id, bowler_id, fielder_id,
                            ))

    for team_id, team in enumerate(teams, start=1):
        insert("teams", (team_id, team))
    for player_id, name in names.items():
        insert("players", (player_id, name))
    conn.commit()
    conn.close()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "wpl.db"
    files = sorted((ROOT / "data").glob("*.json"))
    # Build beside the target and swap in, so a failed run leaves the old database intact.
    tmp = out.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    build(files, tmp)
    tmp.replace(out)
    print(f"Built {out.name} from {len(files)} match files")
