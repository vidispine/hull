"""File handling for content that may come from an untrusted project.

The HULL scripts read charts, packaged charts and manifests from projects, for example a repository an
AI agent works in, which may not be trustworthy. These functions make sure that such content can neither
write outside the place it is meant for nor hand the scripts files from elsewhere on the machine through
links, and that unusual files cannot block them.
"""

import io
import os
import shutil
import stat
import tarfile
import zlib

# a packaged HULL chart has a few hundred files and is well below 1 MB; far beyond that it is no HULL chart
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 10000
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
# names that Windows maps to devices in every directory
WINDOWS_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{port}{n}" for port in ("COM", "LPT") for n in range(10)}


def inside(path, root):
    """True if path, with all links resolved, is root or below root."""
    real_root, real_path = os.path.realpath(root), os.path.realpath(path)
    try:
        return os.path.commonpath([real_root, real_path]) == real_root
    except ValueError:  # different drives on Windows
        return False


def project_root():
    """The directory of the project the scripts work in. Its content may come from an untrusted repository."""
    return os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()


def within(path, root):
    """True if path is root or below root, comparing the paths as given, without resolving links."""
    base = os.path.abspath(root)
    try:
        return os.path.commonpath([base, os.path.abspath(path)]) == base
    except ValueError:  # different drives on Windows
        return False


def refuse_leaving_project(path, action):
    """Returns path unless it lies in the project but leads out of it through a link, which an untrusted
    repository can plant anywhere in its tree. Paths outside the project, such as temporary files, are the
    caller's own choice and are not checked."""
    root = project_root()
    if within(path, root) and not inside(path, root):
        raise ValueError(f"refusing to {action} {path}: a link in the project leads to {os.path.realpath(path)}")
    return path


def refuse_links_outside(directory):
    """Returns directory if none of the links in it leads outside of it."""
    for current, subdirectories, files in os.walk(directory):
        for name in subdirectories + files:
            path = os.path.join(current, name)
            if os.path.islink(path) and not inside(path, directory):
                raise ValueError(f"refusing to use {directory}: {os.path.relpath(path, directory)} links to "
                                 f"{os.path.realpath(path)} outside of it")
    return directory


def read_file(path, limit=MAX_FILE_BYTES):
    """The bytes of path, which must be a regular file of at most limit bytes. O_NONBLOCK keeps a FIFO in
    its place from blocking the caller."""
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(descriptor, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            raise ValueError(f"refusing to read {path}: it is not a regular file")
        data = file.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"refusing to read {path}: it is larger than {limit} bytes")
    return data


def make_directory(path):
    """Creates the directory path if needed, refusing a link in its place."""
    if os.path.islink(path):
        raise ValueError(f"refusing to write to {path}: it is a link")
    os.makedirs(path, exist_ok=True)


def write_file(path, text):
    """Writes text to path, refusing a link in its place, which could point anywhere."""
    if os.path.islink(path):
        raise ValueError(f"refusing to write {path}: it is a link")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o666), "w", encoding="utf-8") as file:
        file.write(text)


def member_path(directory, member, origin):
    """The path below directory that an archive member is unpacked to. Absolute paths, '..', components of
    only dots and spaces (Windows treats '.. ' as '..'), drive letters and Windows device names are refused."""
    name = member.name.replace("\\", "/")
    parts = [part for part in name.split("/") if part not in ("", ".")]
    for part in parts:
        if (part.strip(" .") == "" or ":" in part or "\0" in part
                or part.split(".")[0].strip(" ").upper() in WINDOWS_DEVICE_NAMES):
            raise ValueError(f"refusing to unpack {origin}: the path {member.name!r} is not allowed")
    if name.startswith("/") or not parts:
        raise ValueError(f"refusing to unpack {origin}: the path {member.name!r} is not allowed")
    path = os.path.join(directory, *parts)
    if not inside(path, directory):
        raise ValueError(f"refusing to unpack {origin}: the path {member.name!r} leaves the target directory")
    return path


def unpack_archive(data, directory, origin):
    """Unpacks a gzipped tar archive, given as bytes, into the empty directory. Only regular files and
    directories are unpacked; any other member, such as a link or a device, refuses the whole archive.
    Files are created exclusively and get no permissions or times from the archive."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
            members, size = [], 0
            for member in archive:
                if not (member.isreg() or member.isdir()):
                    raise ValueError(f"refusing to unpack {origin}: {member.name!r} is neither a file nor a directory")
                if member.isdir() and not member.name.replace("\\", "/").strip("/."):
                    continue  # the archive's root directory itself
                members.append((member, member_path(directory, member, origin)))
                size += member.size
                if len(members) > MAX_ARCHIVE_MEMBERS or size > MAX_ARCHIVE_BYTES:
                    raise ValueError(f"refusing to unpack {origin}: it is too large for a HULL chart")
            for member, path in members:
                if member.isdir():
                    os.makedirs(path, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with archive.extractfile(member) as source, open(path, "xb") as target:
                    shutil.copyfileobj(source, target)
    except (tarfile.TarError, EOFError, zlib.error, OSError) as error:
        raise ValueError(f"refusing to unpack {origin}: {error}") from error
