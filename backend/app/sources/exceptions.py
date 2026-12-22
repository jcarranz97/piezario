"""Errors from linking and syncing a repository."""

from app.exceptions import AppExceptionError


class SourceError(AppExceptionError):
    """Any failure talking to the repository. The message is for people."""


class RepoUrlInvalidError(SourceError):
    """Not a GitHub repository address."""

    def __init__(self) -> None:
        super().__init__(
            "REPO_URL_INVALID",
            "Use a GitHub repository address, like "
            "https://github.com/owner/repository.",
            status_code=422,
        )


class RepoUnreachableError(SourceError):
    """The network or GitHub did not answer."""

    def __init__(self, detail: str) -> None:
        super().__init__(
            "REPO_UNREACHABLE",
            f"GitHub could not be reached: {detail}",
            status_code=404,
        )


class SourceTokenRequiredError(SourceError):
    """No token, and GitHub would not show the repository."""

    def __init__(self) -> None:
        super().__init__(
            "SOURCE_TOKEN_REQUIRED",
            "GitHub did not show this repository. It does not exist, or it is "
            "private and needs a read-only token.",
            status_code=403,
        )


class SourceTokenInvalidError(SourceError):
    """A token was used and refused (FR-208)."""

    def __init__(self) -> None:
        super().__init__(
            "SOURCE_TOKEN_INVALID",
            "GitHub refused the token. It may have expired, been revoked, or "
            "not cover this repository; save a new one.",
            status_code=403,
        )


class BranchNotFoundError(SourceError):
    """The repository exists but the branch does not."""

    def __init__(self, branch: str) -> None:
        super().__init__(
            "BRANCH_NOT_FOUND",
            f"The repository has no branch named '{branch}'.",
            status_code=422,
            details={"branch": branch},
        )


class CloneLimitError(SourceError):
    """The clone hit a size or time cap (NFR-010)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=422)


class SourceNotLinkedError(AppExceptionError):
    """A sync was requested before a repository was linked."""

    def __init__(self) -> None:
        super().__init__(
            "SOURCE_NOT_LINKED",
            "Connect a repository before syncing.",
            status_code=409,
        )


class NotAGithubCatalogError(AppExceptionError):
    """Sources and syncs only exist for GitHub-backed catalogs."""

    def __init__(self) -> None:
        super().__init__(
            "NOT_A_GITHUB_CATALOG",
            "This catalog is uploaded here, not synced from GitHub.",
            status_code=409,
        )


class NotAHostedCatalogError(AppExceptionError):
    """Only a catalog the server owns is filled from a repository once."""

    def __init__(self) -> None:
        super().__init__(
            "IMPORT_NEEDS_HOSTED",
            "This catalog is synced from GitHub; there is nothing to copy.",
            status_code=409,
        )


class AlreadyImportedError(AppExceptionError):
    """The copy is made once (FR-324)."""

    def __init__(self) -> None:
        super().__init__(
            "ALREADY_IMPORTED",
            "This catalog was already filled from a repository.",
            status_code=409,
        )


class CatalogNotEmptyError(AppExceptionError):
    """The copy never touches projects that are already there."""

    def __init__(self) -> None:
        super().__init__(
            "CATALOG_NOT_EMPTY",
            "A repository can only be copied into a catalog with no projects.",
            status_code=409,
        )


class SyncAlreadyRunningError(AppExceptionError):
    """One sync at a time per catalog."""

    def __init__(self) -> None:
        super().__init__(
            "SYNC_ALREADY_RUNNING",
            "A sync is already running for this catalog.",
            status_code=409,
        )


class SyncChangeNotFoundError(AppExceptionError):
    """No such pending change in a catalog the caller belongs to."""

    def __init__(self) -> None:
        super().__init__(
            "SYNC_CHANGE_NOT_FOUND",
            "That change does not exist or was already resolved.",
            status_code=404,
        )
