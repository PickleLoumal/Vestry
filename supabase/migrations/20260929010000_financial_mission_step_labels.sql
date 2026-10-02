-- Node kind is a descriptive label, not an executor or permission selector.
-- Preserve existing labels and remove the obsolete closed vocabulary.
ALTER TABLE memory.financial_mission_nodes
    DROP CONSTRAINT IF EXISTS financial_mission_nodes_kind_check;
ALTER TABLE memory.financial_mission_nodes
    DROP CONSTRAINT IF EXISTS financial_mission_nodes_kind_allowed;
