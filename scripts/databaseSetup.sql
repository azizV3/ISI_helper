CREATE TABLE IF NOT EXISTS conversations (
  id BIGSERIAL PRIMARY KEY, --8 byte auto inc int
  user_id BIGINT,         --8byte int
  title TEXT,
  scratchpad TEXT NOT NULL DEFAULT '',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
  id BIGSERIAL PRIMARY KEY,
  conversation_id BIGINT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq INT NOT NULL,
  role TEXT NOT NULL,       -- for filtering
  data  JSONB NOT NULL,      -- the full message dict
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (conversation_id, seq)
);
