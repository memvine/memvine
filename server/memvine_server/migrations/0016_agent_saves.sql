-- 0016 memories an agent saved: origin 'agent'.
--
-- MCP memory_remember is called by an agent, not by a person, so what it stores is no longer marked
-- as a person's ('person', review 'kept'): it is 'agent' and starts 'new', for a person to keep or
-- forget. Memories stored before this keep the origin they have.
ALTER TABLE memory_items DROP CONSTRAINT IF EXISTS memory_items_origin_check;
ALTER TABLE memory_items ADD CONSTRAINT memory_items_origin_check CHECK (origin IN ('synthesis','person','sample','agent'));
