import io
import json
import stat
import zipfile

import pytest

from vestry.plugins.platform.models import (
    PluginManifest,
    PluginPlatformError,
    SkillComponent,
)
from vestry.plugins.platform.packages import PackageRepository
from vestry.plugins.platform.store import PluginStore


def archive(entries):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as bundle:
        for name, value in entries:
            bundle.writestr(name, value)
    return output.getvalue()


def manifest(**updates):
    return PluginManifest(
        package_id="example.docs", name="Docs", version="1", **updates
    )


def test_zip_import_has_immutable_revision_and_owned_skills(tmp_path):
    repo = PackageRepository(tmp_path)
    metadata = manifest(
        skills=(SkillComponent(id="read", path="skills/read/SKILL.md"),)
    )
    payload = archive(
        [
            ("plugin.json", metadata.model_dump_json()),
            (
                "skills/read/SKILL.md",
                "---\nname: read\ndescription: Read\n---\nProtocol",
            ),
        ]
    )
    revision = repo.import_zip(payload)
    assert repo.read_file(revision.revision_id, "skills/read/SKILL.md").endswith(
        b"Protocol"
    )
    assert repo.import_zip(payload).revision_id == revision.revision_id
    path = repo.directory(revision.revision_id) / "skills/read/SKILL.md"
    path.write_text("changed")
    with pytest.raises(PluginPlatformError, match="package_file_changed"):
        repo.read_file(revision.revision_id, "skills/read/SKILL.md")


@pytest.mark.parametrize(
    "name",
    [
        "../escape",
        "/absolute",
        "a/../../escape",
        "C:/escape",
        "a\\escape",
        "a//file",
        "./file",
    ],
)
def test_rejects_path_escape_without_writing(tmp_path, name):
    repo = PackageRepository(tmp_path / "packages")
    payload = archive([("plugin.json", manifest().model_dump_json()), (name, "bad")])
    with pytest.raises(PluginPlatformError, match="invalid_package_path"):
        repo.import_zip(payload)
    assert not repo.root.exists()


def test_rejects_symlinks_and_duplicate_paths(tmp_path):
    link = zipfile.ZipInfo("linked")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(PluginPlatformError, match="unsupported_package_entry"):
        PackageRepository(tmp_path).import_zip(archive([(link, "/private/file")]))
    with (
        pytest.warns(UserWarning),
        pytest.raises(PluginPlatformError, match="duplicate_package_path"),
    ):
        PackageRepository(tmp_path).import_zip(
            archive([("same", "one"), ("same", "two")])
        )


def test_bad_package_does_not_change_previous_revision(tmp_path):
    repo = PackageRepository(tmp_path)
    valid = repo.prepare(manifest())
    with pytest.raises(PluginPlatformError, match="manifest_invalid"):
        repo.import_zip(archive([("plugin.json", json.dumps({"package_id": "bad"}))]))
    assert repo.get(valid.revision_id) == valid
    assert len(list(tmp_path.iterdir())) == 1


def test_uncompressed_limits_and_required_skills(tmp_path, monkeypatch):
    monkeypatch.setattr("vestry.plugins.platform.packages.MAX_FILE_BYTES", 100)
    with pytest.raises(PluginPlatformError, match="resource_limit"):
        PackageRepository(tmp_path).import_zip(archive([("large.txt", "x" * 101)]))
    monkeypatch.undo()
    with pytest.raises(PluginPlatformError, match="skill_missing"):
        PackageRepository(tmp_path).prepare(
            manifest(skills=(SkillComponent(id="read", path="skills/read/SKILL.md"),))
        )


@pytest.mark.parametrize(
    "entry, companion",
    [
        (b"Missing frontmatter", b"Instructions"),
        (b"---\nname: valid\ndescription: Test\n---\n", b"Instructions"),
        (b"---\nname: valid\ndescription: Test\n---\nInstructions", b"\xff"),
    ],
)
def test_invalid_skill_semantics_are_rejected_before_package_publication(
    tmp_path, entry, companion
):
    repo = PackageRepository(tmp_path / "packages")
    with pytest.raises(PluginPlatformError, match="package_skill_invalid"):
        repo.prepare(
            manifest(skills=(SkillComponent(id="read", path="read/SKILL.md"),)),
            files={"read/SKILL.md": entry, "read/workflow.md": companion},
        )
    assert not repo.root.exists()


def test_invalid_skill_upgrade_keeps_installed_working_revision(tmp_path):
    platform = PluginStore(tmp_path)
    metadata = manifest(skills=(SkillComponent(id="read", path="read/SKILL.md"),))
    original = platform.install_bundle(
        "alice",
        archive(
            [
                ("plugin.json", metadata.model_dump_json()),
                ("read/SKILL.md", "---\nname: read\ndescription: Read\n---\nProtocol"),
            ]
        ),
    )
    with pytest.raises(PluginPlatformError, match="package_skill_invalid"):
        platform.install_bundle(
            "alice",
            archive(
                [
                    (
                        "plugin.json",
                        metadata.model_copy(update={"version": "2"}).model_dump_json(),
                    ),
                    ("read/SKILL.md", "Invalid replacement"),
                ]
            ),
        )
    assert platform.get_installation("alice", original.id) == original
    assert platform.packages.read_file(original.revision_id, "read/SKILL.md").endswith(
        b"Protocol"
    )
    assert len(list((tmp_path / "packages").glob("*/revision.json"))) == 1
