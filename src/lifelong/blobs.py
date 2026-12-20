"""The blob store: original files, saved once, named by their SHA-256 hash.

Layout: ``<root>/ab/ab12...ef`` (the first two hex characters make a sub-folder so no
single folder holds millions of files).

A file is written to a temporary name in the same folder, flushed to disk, then renamed
into place. A rename on the same disk is atomic: other code sees either no file or the
complete file, never half of one, even if the laptop loses power mid-copy.
"""

import hashlib
import os
import tempfile
from pathlib import Path

CHUNK = 1024 * 1024


def sha256_file(path: Path) -> str:
    """Hash a file without loading it all into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class BlobStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path_for(self, sha256: str) -> Path:
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError(f"not a SHA-256 hex digest: {sha256!r}")
        return self.root / sha256[:2] / sha256

    def put(self, source: Path) -> tuple[str, int, bool]:
        """Copy ``source`` into the store. Returns (sha256, size, newly_stored)."""
        source = Path(source)
        digest = hashlib.sha256()
        size = 0
        staging_dir = self.root / "_staging"
        staging_dir.mkdir(exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=staging_dir)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out, source.open("rb") as src:
                while chunk := src.read(CHUNK):
                    digest.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            sha = digest.hexdigest()
            final = self.path_for(sha)
            if final.exists():
                tmp.unlink()
                return sha, size, False
            final.parent.mkdir(exist_ok=True)
            os.replace(tmp, final)  # atomic on the same disk
            return sha, size, True
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise

    def verify(self, sha256: str) -> bool:
        """True if the stored file still has the hash it is named after."""
        path = self.path_for(sha256)
        return path.exists() and sha256_file(path) == sha256
