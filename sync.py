import os
import urllib.parse
import requests
from datetime import datetime, timezone

CLAN_TAG = os.environ.get("CLAN_TAG", "").strip().upper()
if not CLAN_TAG.startswith("#"):
    CLAN_TAG = "#" + CLAN_TAG

COC_TOKEN = os.environ.get("COC_API_TOKEN", "").strip()
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

COC_HEADERS = {
    "Authorization": f"Bearer {COC_TOKEN}",
    "Accept": "application/json"
}

SB_HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "resolution=merge-duplicates"
}

ENCODED_TAG = urllib.parse.quote(CLAN_TAG)
BASE_COC_URL = "https://royaleapi.dev"

def sb_get(table, query=""):
    res = requests.get(f"{SUPABASE_URL}/rest/v1/{table}?{query}", headers=SB_HEADERS)
    res.raise_for_status()
    return res.json()

def sb_upsert(table, data, on_conflict=None):
    if not data:
        return
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    if on_conflict:
        url += f"?on_conflict={on_conflict}"
    res = requests.post(url, headers=SB_HEADERS, json=data)
    res.raise_for_status()

def sb_insert(table, data):
    if not data:
        return
    res = requests.post(f"{SUPABASE_URL}/rest/v1/{table}", headers=SB_HEADERS, json=data)
    res.raise_for_status()

def sync_members():
    print("Mengambil data member klan...")
    res = requests.get(f"{BASE_COC_URL}/clans/{ENCODED_TAG}/members", headers=COC_HEADERS)
    res.raise_for_status()
    current_members = res.json().get("items", [])
    current_tags = {m["tag"]: m for m in current_members}

    existing_db = sb_get("members", "select=*")
    db_map = {m["player_tag"]: m for m in existing_db}

    logs = []
    upsert_list = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for tag, m in current_tags.items():
        if tag not in db_map or not db_map[tag].get("is_in_clan"):
            logs.append({
                "player_tag": tag,
                "player_name": m["name"],
                "action": "JOIN"
            })
        upsert_list.append({
            "player_tag": tag,
            "name": m["name"],
            "role": m.get("role", "member"),
            "town_hall": m.get("townHallLevel", 0),
            "is_in_clan": True,
            "last_seen": now_iso
        })

    for tag, db_m in db_map.items():
        if db_m.get("is_in_clan") and tag not in current_tags:
            logs.append({
                "player_tag": tag,
                "player_name": db_m["name"],
                "action": "LEAVE"
            })
            upsert_list.append({
                "player_tag": tag,
                "name": db_m["name"],
                "role": db_m.get("role"),
                "town_hall": db_m.get("town_hall"),
                "is_in_clan": False,
                "last_seen": db_m.get("last_seen")
            })

    sb_upsert("members", upsert_list, on_conflict="player_tag")
    sb_insert("member_logs", logs)
    print(f"Member synced: {len(current_tags)} aktif, {len(logs)} perubahan log.")

def sync_war():
    print("Mengambil data Current War...")
    res = requests.get(f"{BASE_COC_URL}/clans/{ENCODED_TAG}/currentwar", headers=COC_HEADERS)
    if res.status_code != 200:
        print(f"Gagal ambil war (status {res.status_code}): {res.text}")
        return

    war = res.json()
    state = war.get("state")
    if state == "notInWar":
        print("Klan sedang tidak dalam War.")
        return

    war_id = f"{CLAN_TAG}_{war.get('preparationStartTime', '')}"
    clan = war.get("clan", {})
    opp = war.get("opponent", {})

    war_data = [{
        "war_id": war_id,
        "opponent_name": opp.get("name", "Unknown"),
        "opponent_tag": opp.get("tag", ""),
        "team_size": war.get("teamSize", 0),
        "state": state,
        "start_time": war.get("startTime", ""),
        "end_time": war.get("endTime", ""),
        "clan_stars": clan.get("stars", 0),
        "clan_destruction": clan.get("destructionPercentage", 0),
        "opponent_stars": opp.get("stars", 0),
        "opponent_destruction": opp.get("destructionPercentage", 0),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }]
    sb_upsert("wars", war_data, on_conflict="war_id")

    perf_list = []
    for member in clan.get("members", []):
        attacks = member.get("attacks", [])
        att_stars = sum(a.get("stars", 0) for a in attacks)
        att_dest = sum(a.get("destructionPercentage", 0) for a in attacks)

        best_def = member.get("bestOpponentAttack")
        if best_def:
            times_def = 1
            def_stars = best_def.get("stars", 0)
            def_dest = best_def.get("destructionPercentage", 0)
        else:
            times_def = 0
            def_stars = 0
            def_dest = 0

        perf_list.append({
            "war_id": war_id,
            "player_tag": member["tag"],
            "player_name": member["name"],
            "town_hall": member.get("townHallLevel", 0),
            "map_position": member.get("mapPosition", 0),
            "attacks_used": len(attacks),
            "attack_stars": att_stars,
            "attack_destruction": att_dest,
            "times_defended": times_def,
            "defense_stars": def_stars,
            "defense_destruction": def_dest
        })

    sb_upsert("war_performances", perf_list, on_conflict="war_id,player_tag")
    print(f"War synced ({state}): {len(perf_list)} peserta war diperbarui.")

if __name__ == "__main__":
    sync_members()
    sync_war()
