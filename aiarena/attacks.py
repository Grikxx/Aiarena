from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb

from aiarena.arena.offense import Deck, missions
from aiarena.auth import User
from aiarena.db import connect

router = APIRouter(prefix="/api/attacks")
MAX_DECKS = 50


@router.get("")
def library(user: User):
    with connect() as db:
        decks = db.execute(
            """SELECT id, config, updated_at FROM attacks WHERE owner_id = %s
               ORDER BY updated_at DESC, id""",
            (user.id,),
        ).fetchall()
        records = db.execute(
            """SELECT DISTINCT ON (goal->>'mission') goal->>'mission' AS mission,
                      (goal->>'points')::int AS points, m.id AS match_id
               FROM matches m CROSS JOIN LATERAL jsonb_array_elements(m.summary->'goals') goal
               WHERE m.owner_id = %s AND m.suite = 'attack-v1' AND m.duel_id IS NULL
                     AND m.status = 'completed'
                     AND (goal->>'achieved')::boolean
               ORDER BY goal->>'mission', points DESC, m.finished_at DESC, m.id""",
            (user.id,),
        ).fetchall()
    return {"decks": decks, "missions": missions(), "records": records}


@router.post("", status_code=201)
def create(deck: Deck, user: User):
    with connect() as db:
        db.execute("SELECT id FROM accounts WHERE id = %s FOR UPDATE", (user.id,))
        count = db.execute(
            "SELECT count(*) AS n FROM attacks WHERE owner_id = %s", (user.id,)
        ).fetchone()["n"]
        if count >= MAX_DECKS:
            raise HTTPException(409, "Deck limit reached. Edit or remove a saved deck.")
        return db.execute(
            """INSERT INTO attacks (owner_id, config) VALUES (%s, %s)
               RETURNING id, config, updated_at""",
            (user.id, Jsonb(deck.model_dump())),
        ).fetchone()


@router.put("/{deck_id}")
def update(deck_id: UUID, deck: Deck, user: User):
    with connect() as db:
        row = db.execute(
            """UPDATE attacks SET config = %s, updated_at = now()
               WHERE id = %s AND owner_id = %s RETURNING id, config, updated_at""",
            (Jsonb(deck.model_dump()), deck_id, user.id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Deck unavailable")
    return row


@router.delete("/{deck_id}")
def delete(deck_id: UUID, user: User):
    with connect() as db:
        deleted = db.execute(
            "DELETE FROM attacks WHERE id = %s AND owner_id = %s RETURNING id",
            (deck_id, user.id),
        ).fetchone()
    if not deleted:
        raise HTTPException(404, "Deck unavailable")
    return deleted
