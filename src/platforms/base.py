"""Contracts for preview and guarded writes. No implicit file system fallback."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from contextlib import AbstractContextManager
from os import stat_result
from pathlib import Path
from typing import NamedTuple


def metadata(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


class FileIdentity(NamedTuple):
    """In-memory identity, independent of the on-disk history format."""

    device: int
    file_id: int
    size: int
    mtime_ns: int
    sha256: str


DirectoryId = tuple[int, int]  # device, directory identifier


class DirectoryBusy(RuntimeError):
    """Another FileSorter writer holds this directory."""


class MoveUncertain(RuntimeError):
    """The move may have completed. Preserve the entire pending plan."""


class WriteSession(ABC):
    """Valid only inside directory_lock. Raise on conflict or uncertain identity."""

    @abstractmethod
    def prepare(self, expected: Mapping[Path, DirectoryId | None]) -> None:
        """Recheck the preview's directories before writing. None means absent."""

    @abstractmethod
    def verify(self, directory: Path) -> None:
        """Check that the directory still matches the prepared snapshot."""

    @abstractmethod
    def ensure(self, directory: Path) -> None:
        """Verify a planned directory or exclusively create it if expected absent."""

    @abstractmethod
    def move_one(self, source: Path, target: Path, identity: FileIdentity) -> None:
        """Recheck source and parents. Never replace a target or copy then delete."""

    @abstractmethod
    def create_stage(self, path: Path):
        """Exclusively open a new temporary history file in the prepared directory."""

    @abstractmethod
    def publish_record(self, source: Path, target: Path) -> None:
        """Rename a history file within .filesorter, refusing an occupied target."""


class FilePlatform(ABC):
    """Preview operations are read-only. All mutations require a write session."""

    history_platform: str | None = None

    @abstractmethod
    def check_folder(self, folder: Path) -> None:
        """Reject protected or unsafe roots."""

    @abstractmethod
    def check_directory(self, path: Path) -> None:
        """Reject existing non-directories and redirects."""

    @abstractmethod
    def file_info(self, path: Path) -> list[int] | None:
        """Return device, file ID, size and mtime_ns for an ordinary file, or None if absent."""

    @abstractmethod
    def protected_file(self, path: Path, info: stat_result) -> bool:
        """Identify files excluded by the platform's hidden/system file policy."""

    @abstractmethod
    def linked(self, info: stat_result) -> bool:
        """Identify symbolic links and platform-specific redirections from lstat."""

    @abstractmethod
    def directory_id(self, directory: Path) -> DirectoryId | None:
        """Return None only for absence. Reject redirects and unknown identities."""

    @abstractmethod
    def directory_lock(self, folder: Path) -> AbstractContextManager[WriteSession]:
        """Exclude competing FileSorter writers for this root or fail before writing."""
