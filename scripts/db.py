import os, json, asyncpg
from contextlib import asynccontextmanager

pool: asyncpg.Pool | None = None

#opeb a shared batch of reusable connections managed by asyncpgs
async def init_pool():
    global pool
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set. Add it to .env or set it in the terminal.")
    pool = await asyncpg.create_pool(
        url,
        min_size=int(os.environ.get("DB_POOL_MIN", "1")),
        max_size=int(os.environ.get("DB_POOL_MAX", "20")),
    )
#works without constructing a state-holding object and define both hooks as separate methods
@asynccontextmanager
async def conversation_lock(conversation_id: int):
    async with pool.acquire() as conn:           # hold ONE connection for the whole turn
        '''pg_advisory_lock($1) creates an application defined lock in postges identified by conv_id int, 
        if process A is running for conv_id = 12 postgres grants the lock 
         if process B sends another Prompt for conv id =12 it forces process B to wait until process A releases it 
         e.g if a user opens the same conversation id=12 in two different browser tabs and sends 2 prompts
          prompt 1 lands on process A and prompt 2 lands on process B
            it would only accept 1
         '''
        #(replaces __aenter__)
        await conn.execute("SELECT pg_advisory_lock($1)", conversation_id)
        try:
            yield
            #ensures the connection remains for the duration of yield so that 'async with' executes
        finally:
            #(replaces __aexit__)
            await conn.execute("SELECT pg_advisory_unlock($1)", conversation_id)
            #unlocks for conv_id= 12