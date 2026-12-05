"""One resolution rule for original ATS settlements and later official corrections."""
from sqlalchemy import event, func
from sqlalchemy.orm import aliased
from spe.db.models import AtsPrediction, AtsSettlement, AtsCorrection, Game


@event.listens_for(AtsCorrection, "before_update")
@event.listens_for(AtsCorrection, "before_delete")
def immutable_correction(mapper, connection, target):
    raise ValueError("ATS corrections are append-only")


def result_query(db):
    ranked = db.query(AtsCorrection, func.row_number().over(
        partition_by=AtsCorrection.ats_id,
        order_by=(AtsCorrection.settled_at.desc(), AtsCorrection.correction_id.desc())
    ).label("rank")).subquery()
    correction = aliased(AtsCorrection, ranked)
    return (db.query(AtsPrediction, AtsSettlement, correction, Game)
        .join(Game, Game.game_id == AtsPrediction.game_id)
        .outerjoin(AtsSettlement, AtsSettlement.ats_id == AtsPrediction.ats_id)
        .outerjoin(correction, (correction.ats_id == AtsPrediction.ats_id) & (ranked.c.rank == 1)))
