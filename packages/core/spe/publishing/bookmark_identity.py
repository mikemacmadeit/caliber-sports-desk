"""Response-only bookmark keys. Existing stored watchlist payloads are never rewritten."""
from hashlib import sha256


def selection_key(row):
    # Keep the established Research ID byte-for-byte compatible.
    value = [row.get(k) for k in ("game_id", "player_id", "market_id", "side", "line")]
    return sha256(repr(value).encode()).hexdigest()[:24]


def legacy_home_key(value):
    """The original Home slipId, including JavaScript UTF-16 character semantics."""
    raw = value.encode("utf-16-le", errors="surrogatepass")
    units = [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]
    first = second = 0x811c9dc5
    for left, right in zip(units, reversed(units)):
        first = ((first ^ left) * 0x01000193) & 0xffffffff
        second = ((second ^ right) * 0x01000193) & 0xffffffff
    return f"{first:08x}{second:08x}{first ^ second:08x}"


def legacy_home_ids(row):
    game, player, market = row.get("game_id"), row.get("player_name"), row.get("market_id")
    if not game or not player:
        return []
    if market == "anytime_td":
        return [legacy_home_key(f"{game}|anytime_td|{player}")]
    if market and row.get("pick"):
        return [legacy_home_key(f"{game}|{market}|{player}|{row['pick']}")]
    return []


def bookmark_fields(row, *, touchdown=False):
    source = {**row, "market_id": "anytime_td", "side": "yes", "line": None} if touchdown else row
    if not source.get("game_id") or not source.get("player_id"):
        return {}  # Never manufacture a player identity from a display name.
    return {"selection_id": selection_key(source), "legacy_selection_ids": legacy_home_ids(source)}


def unambiguous_aliases(rows):
    targets = {}
    for row in rows:
        if not row.get("player_id"):
            continue
        for alias in legacy_home_ids(row):
            targets.setdefault(alias, set()).add(selection_key(row))
    result = {}
    for alias, keys in targets.items():
        if len(keys) == 1:
            result.setdefault(next(iter(keys)), []).append(alias)
    return result
