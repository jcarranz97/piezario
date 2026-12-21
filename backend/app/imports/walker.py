"""The core invariant, implemented once (§3.4).

    A folder with no non-output subfolders is a project.
    Its ancestor folders are its categories.

With the three qualifications from ``catalog-sources.md``:

* a folder is only a project if it holds at least one visible file or
  one output folder — an empty folder is nothing;
* folders matching ``output_dirs`` belong to their parent, and do not
  make it a category;
* folders matching ``exclude``, and dot-prefixed entries, are neither,
  and their contents are never listed.

Symlinks are skipped, files and folders alike. The tree is untrusted
input (NFR-010): a link committed to a repository could otherwise point
the importer at any file on the server.

This is a port of ``walk()`` in ``web/lib/catalog.ts`` and must agree
with it; the shared fixture corpus in ``tests/fixtures/invariant`` pins
both.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.imports.patterns import is_excluded, matches_pattern


@dataclass
class WalkedFile:
    """One file of a project, relative to the project folder."""

    rel_path: str  # "README.md", "out/plate.3mf"
    abs_path: Path
    size: int
    is_output: bool


@dataclass
class WalkedProject:
    """A folder the invariant says is a project."""

    path: str  # relative to the tree root: "keychains/ysisi-nametag"
    files: list[WalkedFile] = field(default_factory=list[WalkedFile])

    @property
    def name(self) -> str:
        """The folder name."""
        return self.path.rsplit("/", 1)[-1]

    @property
    def categories(self) -> list[str]:
        """Ancestor folder names."""
        return self.path.split("/")[:-1]


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(directory) as it:
            return sorted(it, key=lambda e: e.name)
    except OSError:
        return []


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def _output_files(
    directory: Path,
    root: Path,
    project_dir: Path,
    exclude: list[str],
    out: list[WalkedFile],
) -> None:
    """Every file under an output folder, recursively, flagged as output."""
    for entry in _entries(directory):
        path = Path(entry.path)
        if entry.is_symlink() or is_excluded(entry.name, _rel(root, path), exclude):
            continue
        if entry.is_dir(follow_symlinks=False):
            _output_files(path, root, project_dir, exclude, out)
        elif entry.is_file(follow_symlinks=False):
            out.append(
                WalkedFile(
                    rel_path=path.relative_to(project_dir).as_posix(),
                    abs_path=path,
                    size=entry.stat(follow_symlinks=False).st_size,
                    is_output=True,
                )
            )


def _walk(
    directory: Path,
    root: Path,
    exclude: list[str],
    output_dirs: list[str],
    out: list[WalkedProject],
) -> None:
    visible = [
        e
        for e in _entries(directory)
        if not e.is_symlink()
        and not is_excluded(e.name, _rel(root, Path(e.path)), exclude)
    ]
    files = [e for e in visible if e.is_file(follow_symlinks=False)]
    subdirs = [e for e in visible if e.is_dir(follow_symlinks=False)]
    output = [
        e
        for e in subdirs
        if matches_pattern(e.name, _rel(root, Path(e.path)), output_dirs)
    ]
    categories = [e for e in subdirs if e not in output]

    if categories:
        for entry in categories:
            _walk(Path(entry.path), root, exclude, output_dirs, out)
        return
    # The tree root itself is never a project: it has no name to give one.
    if directory == root or not (files or output):
        return

    project = WalkedProject(path=_rel(root, directory))
    for entry in files:
        project.files.append(
            WalkedFile(
                rel_path=entry.name,
                abs_path=Path(entry.path),
                size=entry.stat(follow_symlinks=False).st_size,
                is_output=False,
            )
        )
    generated: list[WalkedFile] = []
    for entry in output:
        _output_files(Path(entry.path), root, directory, exclude, generated)
    project.files.extend(sorted(generated, key=lambda f: f.rel_path))
    out.append(project)


def walk(
    root: Path, *, exclude: list[str], output_dirs: list[str]
) -> list[WalkedProject]:
    """Every project under ``root``, ordered by path."""
    if not root.is_dir() or root.is_symlink():
        return []
    projects: list[WalkedProject] = []
    _walk(root, root, exclude, output_dirs, projects)
    return sorted(projects, key=lambda p: p.path)
