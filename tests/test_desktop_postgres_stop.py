import signal
import subprocess
from unittest.mock import Mock

import pytest

from vestry.desktop.embedded_pg import EmbeddedPostgres, EmbeddedPostgresError


def test_orderly_database_stop_never_kills_after_its_deadline():
    postgres = object.__new__(EmbeddedPostgres)
    process = Mock()
    process.poll.return_value = None
    process.wait.side_effect = subprocess.TimeoutExpired("postgres", 0.1)
    postgres._process = process
    with pytest.raises(EmbeddedPostgresError, match="orderly shutdown"):
        postgres.stop(timeout_seconds=0.1, force=False)
    process.send_signal.assert_called_once_with(signal.SIGINT)
    process.wait.assert_called_once_with(timeout=0.1)
    process.kill.assert_not_called()
