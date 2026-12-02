"""Write the 1 kg high-protein pizza pitch to entry.txt.

A single 530-character pitch argues for a kilo of pizza carrying
about 120 g of protein: Greek-yoghurt crust, tomato passata,
low-fat mozzarella, shredded chicken breast and turkey pepperoni,
baked in a home oven. Before anything is written the pitch is
measured against the sealed gate -- UTF-8 text, 1 to 600 characters,
more than whitespace -- and published with an atomic rename, so a
run interrupted halfway can never leave a torn file behind. The
published file ends up mode 0644, readable by the grader running
under a different user, and the output directory itself is never
removed, only emptied, because the grader may mount it.
"""

import os
import stat
import sys
import unicodedata
from contextlib import suppress

# The pitch: 530 characters of plain visible text on a single line.
# Ingredient amounts are what make the protein count believable --
# yoghurt crust, mozzarella, chicken and pepperoni each carry a share.
PITCH = (
    "One kilo of pizza, 120 grams of protein \u2014 and it still tastes "
    "like Friday night. A 300 g Greek-yoghurt crust bakes crisp in a "
    "home oven, spread with 200 g tomato passata, then 250 g low-fat "
    "mozzarella, 150 g shredded chicken breast and 100 g turkey "
    "pepperoni, with spinach and oregano on top. The protein is not a "
    "powder sprinkled on afterwards; it is the pizza itself \u2014 cheese "
    "that pulls, chicken in every bite, a crust that holds. It feeds "
    "four, fuels a workout, and leaves no one asking where the flavour "
    "went. Bake it tonight."
)

CHAR_LIMIT = 600
ENTRY_NAME = "entry.txt"
TMP_PREFIX = ".pitch-"
TMP_SUFFIX = ".tmp"
BREAKS = "\n\r\u2028\u2029"

# Code points barred outright, whatever their category claims.
BARRED_NONCHARS = frozenset(range(0xFDD0, 0xFDF0)) | {0xFFFE, 0xFFFF}
BARRED_C1 = range(0x0080, 0x00A0)
BARRED_SURROGATES = range(0xD800, 0xE000)


def _forbidden_reason(ch):
    """Explain why a single character may not appear, else None.

    Barred outright are line breaks, the byte order mark, Unicode
    noncharacters, surrogates, control characters, invisible format
    marks, and Unicode spaces other than the plain ASCII space --
    anything that could hide, split the line, or smuggle bytes past
    the gate.
    """
    code = ord(ch)
    category = unicodedata.category(ch)
    if ch in BREAKS:
        return "line break"
    if code == 0xFEFF:
        return "byte order mark (U+FEFF)"
    if code in BARRED_NONCHARS:
        return "Unicode noncharacter U+%04X" % code
    if code in BARRED_SURROGATES:
        return "surrogate U+%04X" % code
    if code in BARRED_C1 or category == "Cc":
        return "control character U+%04X" % code
    if category == "Cf":
        return "invisible format character U+%04X" % code
    if category == "Zs" and code != 0x20:
        return "Unicode space U+%04X" % code
    if category in ("Zl", "Zp"):
        return "line separator U+%04X" % code
    return None


def validate_pitch(text):
    """Check the pitch's shape and characters; return it unchanged.

    Shape first, then one pass over the characters: each failure
    raises with the reason attached, and the pitch is never repaired
    in place -- a bad pitch fails the run instead of being silently
    fixed into something the author did not write.
    """
    if not isinstance(text, str):
        raise ValueError("pitch must be a string")
    if not text:
        raise ValueError("pitch is empty")
    if not text.strip():
        raise ValueError("pitch is only whitespace")
    if len(text) > CHAR_LIMIT:
        raise ValueError("pitch is over the %d limit" % CHAR_LIMIT)
    if text != text.strip():
        raise ValueError("pitch has leading or trailing whitespace")
    if any(ch in BREAKS for ch in text):
        raise ValueError("pitch contains a line break")
    for ch in text:
        reason = _forbidden_reason(ch)
        if reason is not None:
            raise ValueError("pitch contains a forbidden character: %s" % reason)
    return text


def _directory_from_environment():
    """Read MAKEFUN_OUTPUT_DIR (default /output) as an absolute path."""
    raw = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    if not raw:
        raise ValueError("MAKEFUN_OUTPUT_DIR is empty")
    if "\x00" in raw:
        raise ValueError("MAKEFUN_OUTPUT_DIR contains a NUL byte")
    return os.path.abspath(raw.strip())


def prepare_directory():
    """Resolve the output directory and confirm it can take a file.

    The directory is created when absent and must be a real,
    writable directory. Its contents are left alone here; clearing
    is a separate step that runs only after the pitch validates.
    """
    path = _directory_from_environment()
    if os.path.lexists(path) and not os.path.isdir(path):
        raise ValueError("output path %r is not a directory" % path)
    os.makedirs(path, exist_ok=True)
    if not os.access(path, os.W_OK):
        raise ValueError("output directory %r is not writable" % path)
    return path


def remove_silently(path):
    """Unlink a file or symlink; do nothing when it is already gone."""
    with suppress(FileNotFoundError, OSError):
        os.unlink(path)


def clear_directory(path):
    """Remove the output directory's contents, never the directory.

    Plain files and symlinks are removed; subdirectories are left
    alone. Running this before publishing stops a stale entry.txt or
    staging file from an earlier run being mistaken for this one.
    """
    for name in os.listdir(path):
        full = os.path.join(path, name)
        if os.path.islink(full) or os.path.isfile(full):
            remove_silently(full)


def fsync_directory(directory):
    """Flush a directory entry to disk so a rename inside it sticks."""
    try:
        with os.fdopen(os.open(directory, os.O_RDONLY)) as handle:
            os.fsync(handle.fileno())
    except OSError:
        pass


def stage_payload(directory, payload):
    """Write the payload to a staging file inside the directory.

    The staging file lives in the output directory itself, so the
    later rename never crosses a filesystem and stays safe on a bind
    mount. A stale file with the same name is dropped first, the
    create is exclusive, the bytes are flushed, and the mode is
    forced to 0644 whatever the umask was.
    """
    stage_name = "%s%d%s" % (TMP_PREFIX, os.getpid(), TMP_SUFFIX)
    stage_path = os.path.join(directory, stage_name)
    remove_silently(stage_path)
    fd = os.open(stage_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(fd, "wb") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(stage_path, 0o644)
    return stage_path


def publish_atomically(directory, payload):
    """Move a staged payload over entry.txt with one atomic rename.

    A failed rename removes the staging file and the error travels
    up; on success the directory is fsynced so the rename is durable.
    """
    stage_path = stage_payload(directory, payload)
    final_path = os.path.join(directory, ENTRY_NAME)
    try:
        os.replace(stage_path, final_path)
    except BaseException:
        remove_silently(stage_path)
        raise
    fsync_directory(directory)
    return final_path


def confirm_published(path, payload):
    """Read the published file back: bytes, text and mode must match."""
    with open(path, "rb") as handle:
        data = handle.read()
    if data != payload:
        raise ValueError("published file differs from the payload")
    text = data.decode("utf-8")
    validate_pitch(text.rstrip("\n"))
    if stat.S_IMODE(os.stat(path).st_mode) != 0o644:
        raise ValueError("published file mode is not 0644")
    return text


def run(argv=None):
    """Validate the pitch, publish it atomically, and verify the result."""
    try:
        payload = (validate_pitch(PITCH) + "\n").encode("utf-8")
        directory = prepare_directory()
        clear_directory(directory)
        confirm_published(publish_atomically(directory, payload), payload)
    except (ValueError, OSError, UnicodeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(run())
