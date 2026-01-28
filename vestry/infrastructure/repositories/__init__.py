"""
Infrastructure Repositories - Data Access Implementations.

Concrete implementations of domain repository interfaces.
Each repository handles a specific data source.

Repositories:
    BeancountRepository:
        Reads/writes Beancount ledger files. Handles transaction parsing,
        account extraction, and BQL query execution.

    FireflyTransactionRepository:
        Firefly III REST API integration. Supports transaction CRUD,
        category management, and account synchronization.

    FireflySQLRepository:
        Direct MariaDB access for Firefly III. Used for high-performance
        queries bypassing the REST API overhead.

    FireflyPiggyBankRepository:
        Firefly III REST API integration for piggy banks (virtual savings).
        Supports CRUD operations for savings goals.

Implementation Notes:
    - All repositories are async-first
    - Use connection pooling for database access
    - Implement retry logic for transient failures
    - Transform external data to domain entities

Configuration:
    Repository settings are loaded from `vestry.config.settings`:
    - `FIREFLY_API_URL`: Firefly III base URL
    - `FIREFLY_API_TOKEN`: Personal access token
    - `BEANCOUNT_FILE_PATH`: Path to .beancount ledger file
    - `MARIADB_*`: Database connection parameters
"""

from vestry.infrastructure.repositories.beancount import BeancountRepository
from vestry.infrastructure.repositories.firefly import FireflyTransactionRepository
from vestry.infrastructure.repositories.piggy_bank import FireflyPiggyBankRepository

__all__ = [
    "BeancountRepository",
    "FireflyPiggyBankRepository",
    "FireflyTransactionRepository",
]
