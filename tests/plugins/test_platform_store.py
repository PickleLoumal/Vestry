import base64
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from vestry.plugins.platform.models import (
    CapabilityPolicy,
    ConnectorSpec,
    PluginManifest,
    PluginPlatformError,
)
from vestry.plugins.platform.store import PluginStore


def manifest(version="1", package_id="example.search"):
    return PluginManifest(
        package_id=package_id,
        name="Search",
        version=version,
        connectors=(
            ConnectorSpec(
                id="search", transport="http", url="https://example.test/mcp"
            ),
        ),
    )


def store(tmp_path, encrypted=True):
    return PluginStore(
        tmp_path, base64.b64encode(bytes(range(32))).decode() if encrypted else ""
    )


def test_install_activate_rollback_and_actor_isolation(tmp_path):
    platform = store(tmp_path)
    first = platform.install_manifest("alice", manifest())
    second = platform.install_manifest("alice", manifest("2"))
    assert second.id == first.id
    assert second.revision_id != first.revision_id
    assert platform.get_revision(second.revision_id).manifest.version == "2"
    assert platform.list_installations("bob") == ()
    with pytest.raises(PluginPlatformError, match="installation_not_found"):
        platform.get_installation("bob", first.id)
    restored = platform.rollback(
        "alice", first.id, expected_generation=second.generation
    )
    assert restored.revision_id == first.revision_id
    assert restored.previous_revisions == ()
    quarantined = platform.quarantine("alice", first.id, "invalid_schema")
    with pytest.raises(PluginPlatformError, match="quarantined"):
        platform.set_enabled(
            "alice", first.id, True, expected_generation=quarantined.generation
        )
    platform.activate_revision(
        "alice", first.id, first.revision_id, expected_generation=quarantined.generation
    )
    assert platform.get_installation("alice", first.id).status == "installed"
    assert (
        PluginStore(tmp_path).get_installation("alice", first.id).revision_id
        == first.revision_id
    )


def test_shared_connections_survive_uninstall_and_multiple_accounts(tmp_path):
    platform = store(tmp_path)
    one = platform.install_manifest("alice", manifest(package_id="example.one"))
    two = platform.install_manifest("alice", manifest(package_id="example.two"))
    spec = manifest().connectors[0]
    connection = platform.configure_connection("alice", spec, account_label="Personal")
    other = platform.configure_connection("alice", spec, account_label="Work")
    assert connection.id != other.id
    one = platform.bind_connection(
        "alice",
        one.id,
        "search",
        connection.id,
        expected_installation_generation=one.generation,
        expected_connection_revision=connection.revision,
    )
    platform.bind_connection(
        "alice",
        two.id,
        "search",
        connection.id,
        expected_installation_generation=two.generation,
        expected_connection_revision=connection.revision,
    )
    platform.uninstall("alice", one.id, expected_generation=one.generation)
    assert (
        platform.get_installation("alice", two.id).bindings[0].connection_id
        == connection.id
    )
    assert len(platform.list_connections("alice")) == 2
    with pytest.raises(PluginPlatformError, match="connection_not_found"):
        platform.get_connection("bob", connection.id)
    with pytest.raises(PluginPlatformError, match="connection_not_found"):
        platform.configure_connection(
            "bob",
            spec,
            connection_id=connection.id,
            expected_revision=connection.revision,
        )


def test_secret_rotation_is_encrypted_and_invalidates_binding(tmp_path):
    platform = store(tmp_path)
    connection = platform.configure_connection(
        "alice",
        manifest().connectors[0],
        credentials={"Authorization": "Bearer SENTINEL_SECRET"},
    )
    generation = platform.generation("alice")
    old_ref = connection.secret_ref
    assert old_ref is not None
    assert (
        platform.resolve_secret("alice", old_ref)["Authorization"]
        == "Bearer SENTINEL_SECRET"
    )
    updated = platform.configure_connection(
        "alice",
        manifest().connectors[0],
        connection_id=connection.id,
        expected_revision=connection.revision,
        credentials={"Authorization": "Bearer replacement"},
    )
    new_ref = updated.secret_ref
    assert updated.revision > connection.revision
    assert updated.secret_ref == new_ref != old_ref
    assert platform.generation("alice") > generation
    assert all(
        b"SENTINEL_SECRET" not in path.read_bytes()
        for path in tmp_path.rglob("*")
        if path.is_file()
    )
    with pytest.raises(PluginPlatformError, match="credentials_unavailable"):
        platform.resolve_secret("bob", old_ref)
    disconnected = platform.disconnect(
        "alice", connection.id, expected_revision=updated.revision
    )
    assert disconnected.secret_ref is None and not disconnected.enabled
    with pytest.raises(PluginPlatformError, match="credentials_unavailable"):
        platform.resolve_secret("alice", new_ref)


def test_secrets_never_fall_back_to_plaintext(tmp_path):
    platform = store(tmp_path, encrypted=False)
    with pytest.raises(PluginPlatformError, match="secure_storage_unavailable"):
        platform.configure_connection(
            "alice", manifest().connectors[0], credentials={"token": "secret"}
        )
    assert not platform.list_connections("alice")


def test_returned_models_cannot_mutate_cached_state(tmp_path):
    platform = store(tmp_path)
    spec = manifest().connectors[0].model_copy(update={"env": {"PUBLIC_FLAG": "1"}})
    connection = platform.configure_connection("alice", spec)
    generation = platform.generation("alice")
    returned = platform.get_connection("alice", connection.id)
    returned.env["PUBLIC_FLAG"] = "mutated"
    assert platform.get_connection("alice", connection.id).env == {"PUBLIC_FLAG": "1"}
    assert platform.generation("alice") == generation
    installed = platform.install_manifest("alice", manifest())
    revision = platform.get_revision(installed.revision_id)
    revision.file_digests.clear()
    assert platform.get_revision(installed.revision_id).file_digests


def test_cache_observes_other_store_updates_and_status_is_not_config_revision(tmp_path):
    first = store(tmp_path)
    second = store(tmp_path)
    connection = first.configure_connection("alice", manifest().connectors[0])
    generation = first.generation("alice")
    second.set_connection_status(
        "alice", connection.id, "ready", expected_revision=connection.revision
    )
    assert first.generation("alice") > generation
    assert first.get_connection("alice", connection.id).revision == connection.revision
    second.configure_connection(
        "alice",
        manifest().connectors[0],
        connection_id=connection.id,
        expected_revision=connection.revision,
        account_label="Changed",
    )
    with pytest.raises(PluginPlatformError, match="connection_changed"):
        first.set_connection_status(
            "alice", connection.id, "ready", expected_revision=connection.revision
        )


def test_parallel_installations_do_not_lose_updates(tmp_path):
    def install(index):
        return store(tmp_path).install_manifest(
            "alice", manifest(package_id=f"example.p{index}")
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(install, range(20)))
    assert len(store(tmp_path).list_installations("alice")) == 20


def test_readers_observe_committed_snapshot_while_writer_is_staging(
    tmp_path, monkeypatch
):
    platform = store(tmp_path)
    original = platform.configure_connection("alice", manifest().connectors[0])
    entered = Event()
    release = Event()
    write = platform._atomic_write

    def paused_write(path, data):
        entered.set()
        assert release.wait(5), "test did not release staged write"
        write(path, data)

    monkeypatch.setattr(platform, "_atomic_write", paused_write)
    with ThreadPoolExecutor(max_workers=2) as executor:
        writer = executor.submit(
            platform.configure_connection,
            "alice",
            manifest().connectors[0],
            connection_id=original.id,
            expected_revision=original.revision,
            account_label="Updated",
        )
        try:
            assert entered.wait(5)
            reader = executor.submit(platform.get_connection, "alice", original.id)
            assert reader.result(timeout=1) == original
        finally:
            release.set()
        updated = writer.result(timeout=5)
    assert platform.get_connection("alice", original.id) == updated


def test_workspace_installations_have_independent_state(tmp_path):
    platform = store(tmp_path)
    personal = platform.install_manifest("alice", manifest())
    workspace = platform.install_manifest("alice", manifest(), scope_id="workspace:one")
    assert personal.id != workspace.id
    platform.set_enabled(
        "alice", workspace.id, False, expected_generation=workspace.generation
    )
    assert platform.get_installation("alice", personal.id).enabled


def test_config_failure_keeps_old_target_credentials_and_binding(tmp_path, monkeypatch):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    old = platform.configure_connection(
        "alice",
        manifest().connectors[0],
        credentials={"token": "old"},
        installation_id=installed.id,
        expected_installation_generation=installed.generation,
    )
    bound = platform.get_installation("alice", installed.id)
    observed = []

    def fail_before_commit(_path, _data):
        other = store(tmp_path)
        current = other.get_connection("alice", old.id)
        observed.append(
            (current.url, other.resolve_secret("alice", current.secret_ref))
        )
        raise OSError("injected commit failure")

    monkeypatch.setattr(platform, "_atomic_write", fail_before_commit)
    with pytest.raises(OSError, match="injected"):
        platform.configure_connection(
            "alice",
            manifest()
            .connectors[0]
            .model_copy(update={"url": "https://new.example/mcp"}),
            connection_id=old.id,
            expected_revision=old.revision,
            credentials={"token": "new"},
            installation_id=bound.id,
            expected_installation_generation=bound.generation,
        )
    restarted = store(tmp_path)
    assert observed == [(old.url, {"token": "old"})]
    assert restarted.get_connection("alice", old.id) == old
    assert restarted.get_installation("alice", bound.id) == bound
    assert len(list((tmp_path / "secrets").glob("*.enc"))) == 1


@pytest.mark.parametrize("failure_boundary", ["credentials_synced", "actor_committed"])
def test_configuration_faults_preserve_one_complete_durable_state(
    tmp_path, monkeypatch, failure_boundary
):
    platform = store(tmp_path)
    original = platform.configure_connection(
        "alice", manifest().connectors[0], credentials={"token": "old"}
    )
    if failure_boundary == "credentials_synced":
        from vestry.plugins.platform.store import sync_directory

        def fail_sync(path):
            sync_directory(path)
            if path == tmp_path / "secrets":
                raise OSError("injected failure")

        monkeypatch.setattr("vestry.plugins.platform.store.sync_directory", fail_sync)
    else:
        atomic_write = platform._atomic_write

        def fail_after_commit(path, data):
            atomic_write(path, data)
            raise OSError("injected failure")

        monkeypatch.setattr(platform, "_atomic_write", fail_after_commit)

    with pytest.raises(OSError, match="injected failure"):
        platform.configure_connection(
            "alice",
            manifest().connectors[0].model_copy(update={"url": "https://new.test/mcp"}),
            connection_id=original.id,
            expected_revision=original.revision,
            credentials={"token": "new"},
        )
    restarted = store(tmp_path)
    current = restarted.get_connection("alice", original.id)
    expected = (
        (original.url, {"token": "old"})
        if failure_boundary == "credentials_synced"
        else ("https://new.test/mcp", {"token": "new"})
    )
    assert (
        current.url,
        restarted.resolve_secret("alice", current.secret_ref),
    ) == expected
    assert len(list((tmp_path / "secrets").glob("*.enc"))) == 1


def test_config_and_binding_commit_one_revision_and_reject_stale_writers(tmp_path):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    before = platform.generation("alice")
    connection = platform.configure_connection(
        "alice",
        manifest().connectors[0],
        credentials={"token": "one"},
        installation_id=installed.id,
        expected_installation_generation=installed.generation,
        tool_policy=CapabilityPolicy(disabled_tools=("delete",)),
    )
    assert platform.generation("alice") == before + 1
    bound = platform.get_installation("alice", installed.id)
    assert bound.bindings[0].connection_id == connection.id
    assert bound.generation == installed.generation + 1
    assert not connection.tool_policy.allows("delete")

    def change(label):
        try:
            return (
                store(tmp_path)
                .configure_connection(
                    "alice",
                    manifest().connectors[0],
                    connection_id=connection.id,
                    expected_revision=connection.revision,
                    account_label=label,
                )
                .account_label
            )
        except PluginPlatformError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(change, ("First", "Second")))
    assert results.count("plugin_connection_changed") == 1
    current = platform.get_connection("alice", connection.id)
    assert current.revision == connection.revision + 1
    assert current.tool_policy == connection.tool_policy
    with pytest.raises(PluginPlatformError, match="installation_changed"):
        platform.configure_connection(
            "alice",
            manifest().connectors[0],
            credentials={"token": "unused"},
            installation_id=installed.id,
            expected_installation_generation=installed.generation,
        )
    assert len(platform.list_connections("alice")) == 1
    assert len(list((tmp_path / "secrets").glob("*.enc"))) == 1


def test_incompatible_upgrade_unbinds_and_history_is_bounded(tmp_path):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    connection = platform.configure_connection("alice", manifest().connectors[0])
    platform.bind_connection(
        "alice",
        installed.id,
        "search",
        connection.id,
        expected_installation_generation=installed.generation,
        expected_connection_revision=connection.revision,
    )
    revised = manifest("2").model_copy(
        update={
            "connectors": (
                ConnectorSpec(id="search", transport="stdio", command="local-mcp"),
            ),
        }
    )
    installed = platform.install_manifest("alice", revised)
    assert installed.bindings == ()
    assert platform.get_connection("alice", connection.id) == connection
    for version in range(3, 8):
        installed = platform.install_manifest(
            "alice", revised.model_copy(update={"version": str(version)})
        )
    assert len(installed.previous_revisions) == 3
    assert len(list((tmp_path / "packages").glob("*/revision.json"))) == 4
    platform.uninstall("alice", installed.id, expected_generation=installed.generation)
    assert not list((tmp_path / "packages").glob("*/revision.json"))


def test_gc_preserves_shared_revisions_and_reclaims_rotated_secrets_and_catalogs(
    tmp_path,
):
    platform = store(tmp_path)
    alice = platform.install_manifest("alice", manifest())
    bob = platform.install_manifest("bob", manifest())
    connection = platform.configure_connection(
        "alice", manifest().connectors[0], credentials={"token": "first"}
    )
    foreign = platform.configure_connection(
        "bob", manifest().connectors[0], credentials={"token": "foreign"}
    )
    for index in range(5):
        platform.save_catalog("alice", connection, b"cached")
        old = connection
        connection = platform.configure_connection(
            "alice",
            manifest().connectors[0],
            connection_id=old.id,
            expected_revision=old.revision,
            credentials={"token": str(index)},
        )
        assert platform.read_catalog("alice", old) is None
        with pytest.raises(PluginPlatformError, match="credentials_unavailable"):
            platform.resolve_secret("alice", old.secret_ref)
    assert len(list((tmp_path / "secrets").glob("*.enc"))) == 2
    platform.uninstall("alice", alice.id, expected_generation=alice.generation)
    assert platform.get_revision(bob.revision_id).manifest == manifest()
    platform.disconnect("alice", connection.id, expected_revision=connection.revision)
    assert platform.resolve_secret("bob", foreign.secret_ref) == {"token": "foreign"}
    platform.uninstall("bob", bob.id, expected_generation=bob.generation)
    assert not list((tmp_path / "packages").glob("*/revision.json"))
    assert len(list((tmp_path / "secrets").glob("*.enc"))) == 1


def test_package_quota_failure_retains_previous_revision(tmp_path, monkeypatch):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    size = platform.get_revision(installed.revision_id).size_bytes
    monkeypatch.setattr("vestry.plugins.platform.store.MAX_ACTOR_PACKAGE_BYTES", size)
    with pytest.raises(PluginPlatformError, match="package_quota_exceeded"):
        platform.install_manifest("alice", manifest("2"))
    assert platform.get_installation("alice", installed.id) == installed
    assert len(list((tmp_path / "packages").glob("*/revision.json"))) == 1


def test_other_worker_cannot_activate_cached_revision_reclaimed_by_gc(tmp_path):
    first = store(tmp_path)
    installed = first.install_manifest("alice", manifest())
    second = store(tmp_path)
    assert second.get_revision(installed.revision_id).manifest == manifest()
    first.uninstall("alice", installed.id, expected_generation=installed.generation)
    with pytest.raises(PluginPlatformError, match="package_revision_not_found"):
        second.install_revision("bob", installed.revision_id)
    assert second.list_installations("bob") == ()


def test_stale_disconnect_does_not_remove_updated_credentials(tmp_path):
    platform = store(tmp_path)
    original = platform.configure_connection("alice", manifest().connectors[0])
    updated = platform.configure_connection(
        "alice",
        manifest().connectors[0],
        connection_id=original.id,
        expected_revision=original.revision,
        credentials={"token": "updated"},
    )
    with pytest.raises(PluginPlatformError, match="connection_changed"):
        platform.disconnect("alice", original.id, expected_revision=original.revision)
    assert platform.get_connection("alice", original.id) == updated
    assert platform.resolve_secret("alice", updated.secret_ref) == {"token": "updated"}


def test_account_configuration_cannot_repurpose_shared_connector_identity(tmp_path):
    platform = store(tmp_path)
    original = platform.configure_connection("alice", manifest().connectors[0])
    with pytest.raises(PluginPlatformError, match="plugin_connector_mismatch"):
        platform.configure_connection(
            "alice",
            ConnectorSpec(id="search", transport="stdio", command="new-command"),
            connection_id=original.id,
            expected_revision=original.revision,
        )
    assert platform.get_connection("alice", original.id) == original


def test_catalog_quota_and_health_do_not_change_capability_generation(
    tmp_path, monkeypatch
):
    platform = store(tmp_path)
    one = platform.configure_connection("alice", manifest().connectors[0])
    two = platform.configure_connection("alice", manifest().connectors[0])
    generation = platform.capability_generation("alice")
    monkeypatch.setattr("vestry.plugins.platform.store.MAX_ACTOR_CATALOG_BYTES", 12)
    platform.save_catalog("alice", one, b"12345678")
    platform.save_catalog("alice", two, b"abcdefgh")
    assert platform.read_catalog("alice", one) is None
    assert platform.read_catalog("alice", two) == b"abcdefgh"
    platform.set_connection_status(
        "alice", two.id, "ready", expected_revision=two.revision
    )
    assert platform.capability_generation("alice") == generation
    assert platform.actor_snapshot("alice")[0] == generation


def test_credential_quota_failure_preserves_committed_account(tmp_path, monkeypatch):
    platform = store(tmp_path)
    connection = platform.configure_connection(
        "alice", manifest().connectors[0], credentials={"token": "one"}
    )
    encrypted_size = sum(
        path.stat().st_size for path in (tmp_path / "secrets").iterdir()
    )
    monkeypatch.setattr(
        "vestry.plugins.platform.store.MAX_ACTOR_SECRET_BYTES", encrypted_size
    )
    with pytest.raises(PluginPlatformError, match="credentials_quota_exceeded"):
        platform.configure_connection(
            "alice", manifest().connectors[0], credentials={"token": "two"}
        )
    assert platform.list_connections("alice") == (connection,)
    assert platform.resolve_secret("alice", connection.secret_ref) == {"token": "one"}
    assert len(list((tmp_path / "secrets").iterdir())) == 1


def test_crash_staging_files_are_reclaimed_without_touching_live_state(tmp_path):
    platform = store(tmp_path)
    connection = platform.configure_connection(
        "alice", manifest().connectors[0], credentials={"token": "one"}
    )
    platform.save_catalog("alice", connection, b"catalog")
    staged = [
        tmp_path / "actors" / ".stage-interrupted",
        tmp_path / "secrets" / "tmp-interrupted",
        platform.catalog_path("alice", connection).parent / ".stage-interrupted",
    ]
    for path in staged:
        path.write_bytes(b"uncommitted")
    platform.collect_garbage()
    assert not any(path.exists() for path in staged)
    assert platform.read_catalog("alice", connection) == b"catalog"
    assert platform.resolve_secret("alice", connection.secret_ref) == {"token": "one"}


@pytest.mark.parametrize(
    "operation", ["rollback", "set_enabled", "uninstall", "activate_revision"]
)
def test_installation_mutations_require_matching_generation(tmp_path, operation):
    platform = store(tmp_path)
    original = platform.install_manifest("alice", manifest())
    current = platform.install_manifest("alice", manifest("2"))
    arguments = {
        "rollback": (),
        "set_enabled": (False,),
        "uninstall": (),
        "activate_revision": (original.revision_id,),
    }[operation]
    mutate = getattr(platform, operation)
    before = platform.actor_snapshot("alice")
    with pytest.raises(TypeError, match="expected_generation"):
        mutate("alice", current.id, *arguments)
    with pytest.raises(
        PluginPlatformError, match="plugin_installation_revision_required"
    ):
        mutate("alice", current.id, *arguments, expected_generation=None)
    with pytest.raises(PluginPlatformError, match="plugin_installation_changed"):
        mutate("alice", current.id, *arguments, expected_generation=original.generation)
    assert platform.actor_snapshot("alice") == before


@pytest.mark.parametrize(
    ("revision_field", "entity"),
    [
        ("expected_installation_generation", "installation"),
        ("expected_connection_revision", "connection"),
    ],
)
def test_binding_requires_both_current_revisions(tmp_path, revision_field, entity):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    connection = platform.configure_connection("alice", manifest().connectors[0])
    revisions = {
        "expected_installation_generation": installed.generation,
        "expected_connection_revision": connection.revision,
    }
    arguments = ("alice", installed.id, "search", connection.id)
    before = platform.actor_snapshot("alice")
    with pytest.raises(TypeError, match=revision_field):
        platform.bind_connection(
            *arguments,
            **{key: value for key, value in revisions.items() if key != revision_field},
        )
    with pytest.raises(PluginPlatformError, match=f"plugin_{entity}_revision_required"):
        platform.bind_connection(*arguments, **{**revisions, revision_field: None})
    with pytest.raises(PluginPlatformError, match=f"plugin_{entity}_changed"):
        platform.bind_connection(
            *arguments, **{**revisions, revision_field: revisions[revision_field] + 1}
        )
    assert platform.actor_snapshot("alice") == before


@pytest.mark.parametrize("operation", ["disconnect", "set_connection_status"])
def test_connection_mutations_require_matching_revision(tmp_path, operation):
    platform = store(tmp_path)
    connection = platform.configure_connection("alice", manifest().connectors[0])
    mutate = getattr(platform, operation)
    arguments = ("ready",) if operation == "set_connection_status" else ()
    before = platform.actor_snapshot("alice")
    with pytest.raises(TypeError, match="expected_revision"):
        mutate("alice", connection.id, *arguments)
    with pytest.raises(
        PluginPlatformError, match="plugin_connection_revision_required"
    ):
        mutate("alice", connection.id, *arguments, expected_revision=None)
    with pytest.raises(PluginPlatformError, match="plugin_connection_changed"):
        mutate(
            "alice",
            connection.id,
            *arguments,
            expected_revision=connection.revision + 1,
        )
    assert platform.actor_snapshot("alice") == before


def test_configuration_requires_revision_when_updating_or_binding(tmp_path):
    platform = store(tmp_path)
    installed = platform.install_manifest("alice", manifest())
    connector = manifest().connectors[0]
    connection = platform.configure_connection("alice", connector)
    before = platform.actor_snapshot("alice")
    with pytest.raises(
        PluginPlatformError, match="plugin_connection_revision_required"
    ):
        platform.configure_connection(
            "alice",
            connector,
            connection_id=connection.id,
            credentials={"token": "new"},
        )
    with pytest.raises(
        PluginPlatformError, match="plugin_installation_revision_required"
    ):
        platform.configure_connection(
            "alice",
            connector,
            installation_id=installed.id,
            credentials={"token": "new"},
        )
    assert platform.actor_snapshot("alice") == before
    assert not list((tmp_path / "secrets").glob("*.enc"))
