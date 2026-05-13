Vestry migration backup created at 20260513_232112

Files:
- vestry_ledger_20260513_232112.dump: PostgreSQL custom dump for ledger DB (vestry_ledger, port 5434)
- vestry_rag_20260513_232112.dump: PostgreSQL custom dump for RAG/memory DB (vestry_rag, port 5433)

Restore examples on a new machine after containers are running:
- cat backups/migration_20260513_232112/vestry_ledger_20260513_232112.dump | docker exec -i vestry-ledger-db pg_restore -U vestry -d vestry_ledger --clean --if-exists
- cat backups/migration_20260513_232112/vestry_rag_20260513_232112.dump | docker exec -i <rag-container-name> pg_restore -U vestry -d vestry_rag --clean --if-exists
