"""Manual beta feedback uses Sentry; product response votes remain separate."""

import pytest


@pytest.mark.parametrize("mode", ["public_site", "local_app", "server"])
def test_hosted_feedback_route_is_retired(monkeypatch, mode):
    from vestry.presentation import app as app_module

    monkeypatch.setattr(app_module.settings, "runtime_mode", mode)
    app = app_module.create_app()
    assert "/feedback" not in app.openapi()["paths"]
    assert not hasattr(app.state, "feedback_notification_worker")
