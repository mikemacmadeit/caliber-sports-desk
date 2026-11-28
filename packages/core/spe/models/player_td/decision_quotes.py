"""Select an executable pregame quote before comparing payouts across books."""
import math
from datetime import timedelta

from spe.db.base import as_utc
from spe.market.odds import american_to_implied
from spe.models.player_td.scorer_value import MAX_PRICE_AGE_HOURS


def fresh_offers(ticks, cutoff):
    cutoff = as_utc(cutoff)
    latest = {}
    for player_id, tick in ticks:
        price = tick.price_american
        captured = as_utc(tick.captured_at)
        source = as_utc(tick.source_at)
        observed = as_utc(getattr(tick, 'observed_at', captured))
        if (not player_id or not tick.bookmaker_id or isinstance(price, bool)
                or not isinstance(price, (int, float)) or not math.isfinite(price) or abs(price) < 100
                or tick.is_live or not captured or not source or not observed
                or not source <= captured <= cutoff or observed > cutoff
                or cutoff-source > timedelta(hours=MAX_PRICE_AGE_HOURS)
                or getattr(tick, 'quality_status', '') in ('invalid', 'quarantined')):
            continue
        key = (player_id, tick.bookmaker_id)
        if key not in latest or (captured, str(tick.tick_id)) > (as_utc(latest[key].captured_at), str(latest[key].tick_id)):
            latest[key] = tick
    offers = {}
    for (player_id, _), tick in latest.items():
        current = offers.get(player_id)
        rank = lambda q: (american_to_implied(q.price_american), -as_utc(q.source_at).timestamp(), q.bookmaker_id)
        if current is None or rank(tick) < rank(current):
            offers[player_id] = tick
    return offers
