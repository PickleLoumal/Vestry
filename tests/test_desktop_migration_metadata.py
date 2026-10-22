"""Desktop executes migrations without importing autogeneration-only models."""
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest


@pytest.mark.parametrize('metadata_provided', [False, True])
def test_migration_environment_keeps_cli_metadata_and_executes_desktop_revisions(
    metadata_provided,
):
    probe = dedent('''
        import runpy
        from unittest.mock import Mock
        from alembic import context
        from alembic.config import Config
        import sys

        config = Config()
        if METADATA_PROVIDED:
            config.attributes['target_metadata'] = None
        context.config = config
        context.is_offline_mode = lambda: True
        context.configure = Mock()
        context.begin_transaction = Mock()
        context.begin_transaction.return_value.__enter__ = Mock()
        context.begin_transaction.return_value.__exit__ = Mock()
        context.run_migrations = Mock()
        runpy.run_path('alembic/env.py')
        context.run_migrations.assert_called_once()
        metadata = context.configure.call_args.kwargs['target_metadata']
        if METADATA_PROVIDED:
            assert metadata is None
            assert 'vestry.ledger.models' not in sys.modules
            assert 'vestry.imports.models' not in sys.modules
        else:
            assert metadata is not None
            assert 'vestry.ledger.models' in sys.modules
            assert 'vestry.imports.models' in sys.modules
    ''').replace('METADATA_PROVIDED', repr(metadata_provided))
    result = subprocess.run(
        [sys.executable, '-c', probe], capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1], timeout=30,
    )
    assert result.returncode == 0, result.stderr
