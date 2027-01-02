"""Тесты динамического провайдера версии (Этап 4)."""
import json

from desktop.core.version_provider import get_version_info, write_version_metadata


def test_version_provider_git_live():
    info = get_version_info()
    assert info["source"] == "git"
    assert info["version"] != "1.0.0"
    assert info["commit"]
    assert "g" in info["version"] or info["tag"]


def test_version_provider_release_metadata_fallback(tmp_path):
    (tmp_path / "VERSION").write_text("2.3.4\n", encoding="utf-8")
    info_file = get_version_info(str(tmp_path))
    assert info_file["source"] == "version_file"
    assert info_file["version"] == "2.3.4"

    meta_dir = tmp_path / "desktop"
    meta_dir.mkdir()
    (meta_dir / "version.json").write_text(
        json.dumps({"version": "2.4.0+5.gabc1234", "commit": "abc1234", "branch": "master"}),
        encoding="utf-8",
    )
    info_meta = get_version_info(str(tmp_path))
    assert info_meta["source"] == "release_metadata"
    assert info_meta["version"] == "2.4.0+5.gabc1234"
    assert info_meta["commit"] == "abc1234"


def test_write_version_metadata_roundtrip(tmp_path):
    (tmp_path / "VERSION").write_text("3.1.0\n", encoding="utf-8")
    written = write_version_metadata(str(tmp_path))
    assert written["version"] == "3.1.0"
    meta_path = tmp_path / "desktop" / "version.json"
    assert meta_path.is_file()
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    assert data["version"] == "3.1.0"
