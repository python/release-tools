import builtins
import contextlib
import io
import tarfile
from collections.abc import Iterator
from contextlib import nullcontext as does_not_raise
from pathlib import Path
from typing import Any, cast
from unittest.mock import Mock

import pytest

import run_release
from release import ReleaseShelf, Tag
from run_release import (
    BLURB_VERSION_PATTERN,
    SIGSTORE_VERSION_PATTERN,
    ReleaseException,
)


@pytest.mark.parametrize(
    ["version", "pattern", "minimum"],
    [
        ("blurb version 2.2.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("blurb version 2.10.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("blurb version 3.0.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("sigstore 4.0", SIGSTORE_VERSION_PATTERN, (4, 0)),
        ("sigstore 4.0.0", SIGSTORE_VERSION_PATTERN, (4, 0)),
        ("sigstore 4.1.0", SIGSTORE_VERSION_PATTERN, (4, 0)),
    ],
)
def test_check_tool_version_success(
    version: str, pattern: str, minimum: tuple[int, ...]
) -> None:
    # Verify runs with no exceptions
    run_release.check_tool_version("tool", version, pattern, minimum)


@pytest.mark.parametrize(
    ["version", "pattern", "minimum"],
    [
        ("blurb version 1.3.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("blurb version 2.1.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("sigstore 3.6.6", SIGSTORE_VERSION_PATTERN, (4, 0)),
        ("sigstore 4.0.0", BLURB_VERSION_PATTERN, (2, 2)),
        ("", BLURB_VERSION_PATTERN, (2, 2)),
    ],
)
def test_check_tool_version_exception(
    version: str, pattern: str, minimum: tuple[int, ...]
) -> None:
    expected = ".".join(str(part) for part in minimum)
    with pytest.raises(
        ReleaseException,
        match=rf"tool version not detected or not valid\. Expecting >= {expected}",
    ):
        run_release.check_tool_version("tool", version, pattern, minimum)


@pytest.mark.parametrize(
    ["url", "expected"],
    [
        ("github.com/hugovk/cpython.git", "hugovk"),
        ("git@github.com:hugovk/cpython.git", "hugovk"),
        ("https://github.com/hugovk/cpython.git", "hugovk"),
    ],
)
def test_extract_github_owner(url: str, expected: str) -> None:
    assert run_release.extract_github_owner(url) == expected


def test_invalid_extract_github_owner() -> None:
    with pytest.raises(
        ReleaseException,
        match="Could not parse GitHub owner from 'origin' remote URL: "
        "https://example.com",
    ):
        run_release.extract_github_owner("https://example.com")


@pytest.mark.parametrize(
    ["release_tag", "git_current_branch", "expectation"],
    [
        # Success cases
        ("3.15.0rc1", "3.15\n", does_not_raise()),
        ("3.15.0b3", "3.15\n", does_not_raise()),
        ("3.15.0b2", "3.15\n", does_not_raise()),
        ("3.15.0b1", "main\n", does_not_raise()),
        ("3.15.0a6", "main\n", does_not_raise()),
        ("3.14.3", "3.14\n", does_not_raise()),
        ("3.13.12", "3.13\n", does_not_raise()),
        # Failure cases
        (
            "3.15.0rc1",
            "main\n",
            pytest.raises(ReleaseException, match="on main branch, expected 3.15"),
        ),
        (
            "3.15.0b1",
            "3.15\n",
            pytest.raises(ReleaseException, match="on 3.15 branch, expected main"),
        ),
        (
            "3.15.0a6",
            "3.14\n",
            pytest.raises(ReleaseException, match="on 3.14 branch, expected main"),
        ),
        (
            "3.14.3",
            "main\n",
            pytest.raises(ReleaseException, match="on main branch, expected 3.14"),
        ),
    ],
)
def test_check_cpython_repo_branch(
    monkeypatch: pytest.MonkeyPatch,
    release_tag: str,
    git_current_branch: str,
    expectation: contextlib.AbstractContextManager[object],
) -> None:
    # Arrange
    db = {"release": Tag(release_tag), "git_repo": "/fake/repo"}
    monkeypatch.setattr(
        "run_release.subprocess.check_output",
        lambda *args, **kwargs: git_current_branch,
    )

    # Act / Assert
    with expectation:
        run_release.check_cpython_repo_branch(cast(ReleaseShelf, db))


@pytest.mark.parametrize(
    ["age_seconds", "user_continues", "expectation"],
    [
        # Recent repo (< 1 day) - no question asked
        (3600, None, does_not_raise()),
        # Old repo (> 1 day) + user says yes
        (90000, True, does_not_raise()),
        # Old repo (> 1 day) + user says no
        (90000, False, pytest.raises(ReleaseException, match="repository is old")),
    ],
)
def test_check_cpython_repo_age(
    monkeypatch: pytest.MonkeyPatch,
    age_seconds: int,
    user_continues: bool | None,
    expectation: contextlib.AbstractContextManager[object],
) -> None:
    # Arrange
    db = {"release": Tag("3.15.0a6"), "git_repo": "/fake/repo"}
    current_time = 1700000000
    commit_timestamp = current_time - age_seconds

    def fake_check_output(cmd: list[str], **kwargs: Any) -> str:
        cmd_str = " ".join(cmd)
        if "%ct" in cmd_str:
            return f"{commit_timestamp}\n"
        if "%cr" in cmd_str:
            return "some time ago\n"
        return ""

    monkeypatch.setattr("run_release.subprocess.check_output", fake_check_output)
    monkeypatch.setattr("run_release.time.time", lambda: current_time)
    if user_continues is not None:
        monkeypatch.setattr(run_release, "ask_question", lambda _: user_continues)

    # Act / Assert
    with expectation:
        run_release.check_cpython_repo_age(cast(ReleaseShelf, db))


def test_check_magic_number() -> None:
    db = {
        "release": Tag("3.14.0rc1"),
        "git_repo": str(Path(__file__).parent / "magicdata"),
    }
    with pytest.raises(ReleaseException, match="Magic numbers in .* don't match"):
        run_release.check_magic_number(cast(ReleaseShelf, db))


def prepare_fake_docs(tmp_path: Path, content: str) -> None:
    docs_path = tmp_path / "3.13.0rc1/docs"
    docs_path.mkdir(parents=True)
    tarball = tarfile.open(docs_path / "python-3.13.0rc1-docs-html.tar.bz2", "w:bz2")
    with tarball:
        tarinfo = tarfile.TarInfo("index.html")
        tarinfo.size = len(content)
        tarball.addfile(tarinfo, io.BytesIO(content.encode()))


@contextlib.contextmanager
def fake_answers(monkeypatch: pytest.MonkeyPatch, answers: list[str]) -> Iterator[None]:
    """Monkey-patch input() to give the given answers. All must be consumed."""

    answers_left = list(answers)

    def fake_input(question: str) -> str:
        print(question, "--", answers_left[0])
        return answers_left.pop(0)

    with monkeypatch.context() as ctx:
        ctx.setattr(builtins, "input", fake_input)
        yield
    assert answers_left == []


def test_check_doc_unreleased_version_no_file(tmp_path: Path) -> None:
    db = {
        "release": Tag("3.13.0rc1"),
        "git_repo": str(tmp_path),
    }
    with pytest.raises(AssertionError):
        # There should be a docs artefact available
        run_release.check_doc_unreleased_version(cast(ReleaseShelf, db))


def test_check_doc_unreleased_version_no_file_alpha(tmp_path: Path) -> None:
    db = {
        "release": Tag("3.13.0a1"),
        "git_repo": str(tmp_path),
    }
    # No docs artefact needed for alphas
    run_release.check_doc_unreleased_version(cast(ReleaseShelf, db))


def test_check_doc_unreleased_version_ok(tmp_path: Path) -> None:
    prepare_fake_docs(
        tmp_path,
        "<div>New in 3.13</div>",
    )
    db = {
        "release": Tag("3.13.0rc1"),
        "git_repo": str(tmp_path),
    }
    run_release.check_doc_unreleased_version(cast(ReleaseShelf, db))


def test_check_doc_unreleased_version_not_ok(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prepare_fake_docs(
        tmp_path,
        "<div>New in 3.13.0rc1 (unreleased)</div>",
    )
    db = {
        "release": Tag("3.13.0rc1"),
        "git_repo": str(tmp_path),
    }
    with fake_answers(monkeypatch, ["no"]), pytest.raises(AssertionError):
        run_release.check_doc_unreleased_version(cast(ReleaseShelf, db))


def test_check_doc_unreleased_version_waived(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    prepare_fake_docs(
        tmp_path,
        "<div>New in 3.13.0rc1 (unreleased)</div>",
    )
    db = {
        "release": Tag("3.13.0rc1"),
        "git_repo": str(tmp_path),
    }
    with fake_answers(monkeypatch, ["yes"]):
        run_release.check_doc_unreleased_version(cast(ReleaseShelf, db))


def test_update_whatsnew_toctree(tmp_path: Path) -> None:
    # Arrange
    # Only first beta triggers update
    db = {"release": Tag("3.14.0b1")}

    original_toctree_file = Path(__file__).parent / "whatsnew_index.rst"
    toctree__file = tmp_path / "patchlevel.h"
    toctree__file.write_text(original_toctree_file.read_text())

    # Act
    run_release.update_whatsnew_toctree(cast(ReleaseShelf, db), str(toctree__file))

    # Assert
    new_contents = toctree__file.read_text()
    assert "   3.15.rst\n   3.14.rst\n" in new_contents


@pytest.mark.parametrize(
    ["version", "post_315", "msi_jit"],
    [
        ("3.13.12", "false", "false"),
        ("3.14.3", "false", "true"),
        ("3.15.0b1", "true", "true"),
        ("3.16.0a1", "true", "false"),
    ],
)
def test_windows_build_parameters(version: str, post_315: str, msi_jit: str) -> None:
    # Act
    parameters = run_release.windows_build_parameters(Tag(version), "hugovk", "abc123")

    # Assert
    assert parameters == {
        "GitRemote": "(Other)",
        "GitRemote_Other": "hugovk",
        "SourceTag": f"v{version}",
        "SourceCommit": "abc123",
        "DoPublish": "true",
        "Post315OutputDir": post_315,
        "DoTailCalling": post_315,
        "DoMSI": msi_jit,
        "DoJIT": msi_jit,
    }


@pytest.mark.parametrize(
    ["use_api", "expected_id", "expected_output"],
    [
        ("yes", 12345, "buildId=12345&view=results"),
        ("no", None, "Click:\t'Run pipeline'"),
    ],
)
def test_start_windows_build(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    use_api: str,
    expected_id: int | None,
    expected_output: str,
) -> None:
    # Arrange
    db = {
        "release": Tag("3.15.0b1"),
        "security_release": False,
        "git_repo": Path("cpython"),
    }
    monkeypatch.setattr(run_release, "get_commit_sha", lambda *_: "abc123")
    monkeypatch.setattr(
        run_release,
        "get_origin_remote_url",
        lambda _: "https://github.com/hugovk/cpython.git",
    )
    start = Mock(return_value=12345)
    monkeypatch.setattr(run_release, "start_windows_build_via_api", start)

    # Act
    with fake_answers(monkeypatch, [use_api, "yes"]):
        run_release.start_windows_build(cast(ReleaseShelf, db))

    # Assert
    assert db["windows_build_id"] == expected_id
    assert start.called == (use_api == "yes")
    assert expected_output in capsys.readouterr().out

    # The build ID is passed on to the platform release managers
    with fake_answers(monkeypatch, ["yes"]):
        run_release.send_email_to_platform_release_managers(cast(ReleaseShelf, db))
    expected = expected_id or "[ENTER-BUILD-ID-HERE]"
    assert f"buildId={expected}&view=results" in capsys.readouterr().out


@pytest.mark.parametrize(
    "task",
    [
        run_release.start_windows_build,
        run_release.send_email_to_platform_release_managers,
    ],
)
def test_skip_platform_tasks_for_security_release(
    task: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    # No git_repo in db: the task must return before touching the repo
    db = {
        "release": Tag("3.13.12"),
        "security_release": True,
    }

    # Act
    task(cast(ReleaseShelf, db))

    # Assert
    assert "Skipping: security releases are source-only" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("version", "windows_file"),
    [
        ("3.15.0a1", "python-3.15.0a1.exe"),
        ("3.16.0a1", "windows-3.16.0a1.json"),
    ],
)
def test_wait_until_all_files_are_in_folder_windows(
    monkeypatch: pytest.MonkeyPatch, version: str, windows_file: str
) -> None:
    files = [f"Python-{version}.tgz", f"python-{version}-macos11.pkg"]
    client = Mock()
    ftp_client = client.open_sftp.return_value
    ftp_client.listdir.side_effect = [files, [*files, windows_file]]
    monkeypatch.setattr("run_release.paramiko.SSHClient", lambda: client)
    sleep = Mock()
    monkeypatch.setattr("run_release.time.sleep", sleep)
    db = {
        "release": Tag(version),
        "security_release": False,
        "ssh_user": "release-manager",
        "ssh_key": None,
    }

    run_release.wait_until_all_files_are_in_folder(cast(ReleaseShelf, db))

    assert ftp_client.listdir.call_count == 2
    sleep.assert_called_once_with(1)
