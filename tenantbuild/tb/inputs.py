"""Customer input files, sealed (TB-011). Stdlib plus the openssl command line.

Demo data is fictional and sits in demo/ in plain text. A customer's file never does: it is sealed to the input key
and only the ciphertext is committed, under inputs/. A run unseals it in memory with the private key from the
TB_INPUT_KEY secret and reads it through the same template, plan and apply path as a demo file. Nothing writes the
plain text to disk in the run, and the public log only ever gets counts.

    python3 -m tb.cli seal-input <file.csv> inputs/<name>.csv.cms     (the file comes from outside the repository,
                                                                     or from tenantbuild/local/, which git ignores)

Like timeline/seal.sh (SEC-045), the plain text is padded with zero bytes to the next size band before it is
encrypted (16 KiB, 64 KiB, 256 KiB, 1 MiB, 4 MiB, then whole multiples of 4 MiB), because the committed file's size
is public and would otherwise hint at a row count. Unsealing drops the padding.

The key pair is separate from the one that seals run output, so a workflow that reads inputs cannot open results.
inputs/new_key.sh makes it: the owner runs it once, commits inputs/recipient.pem and stores the private key as the
TB_INPUT_KEY Actions secret in the main-only environment, and the script deletes its copy.
"""
import os, subprocess, tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.realpath(os.path.dirname(HERE))
INPUTS = os.path.join(HERE, "inputs")
RECIPIENT = os.path.join(INPUTS, "recipient.pem")
PLAIN_DIRS = ("demo", os.path.join("tests", "fixtures"), "local")   # fictional data, or a person's own git-ignored folder
BANDS = [16 << 10, 64 << 10, 256 << 10, 1 << 20, 4 << 20]


class InputError(ValueError):
    pass


def band(n):
    for b in BANDS:
        if n <= b:
            return b
    return -(-n // BANDS[-1]) * BANDS[-1]


def _inside(path, folder):
    p, f = os.path.realpath(path), os.path.realpath(folder)
    return p == f or p.startswith(f + os.sep)


def seal(src, out, cert=None):
    """Encrypt a customer CSV to the input key. The source must not be a tracked repository file."""
    cert = cert or RECIPIENT
    if not os.path.exists(cert):
        raise InputError("no input key yet: the owner runs tenantbuild/inputs/new_key.sh once (see inputs/README.md)")
    if _inside(src, REPO) and not _inside(src, os.path.join(HERE, "local")):
        raise InputError("a customer file inside the repository would be published: keep it outside, or in tenantbuild/local/")
    if not out.endswith(".csv.cms"):
        raise InputError("name the sealed file <name>.csv.cms")
    raw = open(src, "rb").read()
    if b"\0" in raw:
        raise InputError("the file holds zero bytes: it is not a CSV")
    raw.decode("utf-8-sig")   # refuses a file that is not text
    padded = raw + b"\0" * (band(len(raw)) - len(raw))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    r = subprocess.run(["openssl", "cms", "-encrypt", "-binary", "-aes256", "-outform", "DER", "-out", out, cert],
                       input=padded, capture_output=True)
    if r.returncode:
        raise InputError("openssl could not seal the file")
    return {"file": out, "size_band": band(len(raw))}


def unseal(path, key_pem=None):
    """The plain text of a sealed input, in memory. The key comes from TB_INPUT_KEY unless given."""
    key_pem = key_pem if key_pem is not None else os.environ.get("TB_INPUT_KEY", "")
    if not key_pem.strip():
        raise InputError("this request names a sealed input but TB_INPUT_KEY is not set")
    # openssl reads the key from a pipe, so the private key is never written to disk
    r = subprocess.run(["openssl", "cms", "-decrypt", "-binary", "-inform", "DER", "-in", path, "-inkey", "/dev/stdin"],
                       input=key_pem.encode(), capture_output=True)
    if r.returncode:
        raise InputError("the sealed input could not be opened with TB_INPUT_KEY")
    return r.stdout.rstrip(b"\0").decode("utf-8-sig")


def read(rel, here=HERE):
    """A step's data file, named relative to tenantbuild/: a sealed input under inputs/, or plain text under demo/ or
    tests/fixtures/ (fictional data) or local/ (a person's own machine; git ignores it). Anything else is refused."""
    p = os.path.realpath(os.path.join(here, rel))
    if not _inside(p, here):
        raise InputError("data path must stay inside tenantbuild/")
    if rel.endswith(".csv.cms"):
        if not _inside(p, os.path.join(here, "inputs")):
            raise InputError("a sealed input must sit in tenantbuild/inputs/")
        return unseal(p)
    if any(_inside(p, os.path.join(here, d)) for d in PLAIN_DIRS):
        return open(p, encoding="utf-8-sig").read()
    raise InputError("plain data files may only come from demo/ or tests/fixtures/ (fictional) or local/; "
                     "seal a customer file into inputs/")
