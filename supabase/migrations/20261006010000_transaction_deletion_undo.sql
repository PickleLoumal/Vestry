DO $migration$
        DECLARE
            definition text;
            old_clause text := $old$ELSIF journal_row.status IN ('posted', 'voided')
                  AND successor_count <> 0 THEN$old$;
            new_clause text := $new$ELSIF journal_row.status = 'posted'
                  AND successor_count <> 0 THEN$new$;
        BEGIN
            SELECT pg_get_functiondef('vestry_assert_journal_shape(uuid)'::regprocedure)
              INTO definition;
            IF strpos(definition, old_clause) = 0 THEN
                RAISE EXCEPTION 'Journal shape contract does not match the expected predecessor';
            END IF;
            EXECUTE replace(definition, old_clause, new_clause);
        END
        $migration$;
