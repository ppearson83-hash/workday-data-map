"""AI-007: build the word vectors that search_map uses (mcp/search/vectors.json). Run by hand, not in the pipeline.

    pip install msgpack==1.1.0                         # numpy comes from requirements.lock
    # unzip vocab/key2row, vocab/strings.json and vocab/vectors from the en_core_web_lg 3.8.0 wheel
    # (github.com/explosion/spacy-models releases, MIT; its vectors are Explosion's, CC0) into DIR as
    # key2row.bin, strings.bin and vectors.bin
    python3 mcp/search/build_vectors.py DIR [--dim 64]

What it reads, and nothing else (the list goes through security/wall/walled.py first; a walled input stops the build):
  - the published map's names: tables, business objects, columns and fields, business processes, operations
    (mcp/data/map.json.gz, catalog metadata only, no tenant data);
  - this project's own prose for everyday words (BACKLOG.md, backlog/wishlists/, docs/*.md) and mcp/search/glossary.json;
  - the general-English word vectors above.

What it writes: for every word in the map's names a 64-number vector (PCA of the 300-number word vector, int8), and
for everyday words that are not in the map's names their nearest map words (cosine >= 0.5, at most 3). search_map
builds each object's vector from its name words at load, so the bundle holds no per-object vectors.
A second model adds a second entry to `models`; the entry's fields stay the same (model, dim, build_date, ...).
"""
import argparse, base64, collections, datetime, glob, gzip, hashlib, json, os, re, subprocess, sys

import msgpack
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'security', 'wall'))
import walled  # noqa: E402

OUT = os.path.join(ROOT, 'mcp', 'search', 'vectors.json')
GLOSSARY = os.path.join(ROOT, 'mcp', 'search', 'glossary.json')
MODEL = 'en_core_web_lg-3.8.0'
WORD = re.compile(r'[a-z]+')


def words(s):
    return WORD.findall(str(s or '').lower())


M, MASK = 0xc6a4a7935bd1e995, (1 << 64) - 1


def murmur64a(data, seed=1):
    """spaCy's string hash (MurmurHash64A, seed 1): the key of a word in key2row."""
    h = (seed ^ (len(data) * M)) & MASK
    n = len(data) // 8
    for i in range(n):
        k = (int.from_bytes(data[i * 8:i * 8 + 8], 'little') * M) & MASK
        k ^= k >> 47
        h = ((h ^ ((k * M) & MASK)) * M) & MASK
    t = data[n * 8:]
    if t:
        for i in reversed(range(len(t))):
            h ^= t[i] << (8 * i)
        h = (h * M) & MASK
    h ^= h >> 47
    h = (h * M) & MASK
    return h ^ (h >> 47)


def map_words():
    B = json.load(gzip.open(os.path.join(ROOT, 'mcp', 'data', 'map.json.gz')))
    c = collections.Counter()
    for t in B['tables']:
        c.update(words(t['id']) + words(t['business_object']))
    for x in B['columns']:
        c.update(words(x['column']) + words(x['field']))
    for b in B['business_processes']:
        c.update(words(b['name']))
    for o in B['operations']:
        c.update(words(o['id'].split('.', 1)[1]) + words(o['object']))
    for v in json.load(open(GLOSSARY))['terms'].values():
        for phrase in v:
            c.update(words(phrase))
    return c


def prose_files():
    return sorted([os.path.join(ROOT, 'BACKLOG.md')] + glob.glob(os.path.join(ROOT, 'backlog', 'wishlists', '*.json'))
                  + glob.glob(os.path.join(ROOT, 'docs', '*.md')))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir')
    ap.add_argument('--dim', type=int, default=64)
    a = ap.parse_args()
    inputs = ['map.tables', 'map.columns', 'map.processes', 'map.apis', os.path.join(ROOT, 'mcp', 'data', 'map.json.gz'), GLOSSARY] + prose_files()
    bad = [(i, why) for i in inputs if (why := walled.why_walled(i))]
    if bad:
        sys.exit(f'walled input, nothing built: {bad}')
    k2r = msgpack.unpackb(open(os.path.join(a.dir, 'key2row.bin'), 'rb').read(), strict_map_key=False)
    V = np.load(os.path.join(a.dir, 'vectors.bin'), mmap_mode='r')
    src_sha = hashlib.sha256(open(os.path.join(a.dir, 'vectors.bin'), 'rb').read()).hexdigest()

    def vec(w):
        r = k2r.get(murmur64a(w.encode()))
        return None if r is None else np.asarray(V[r], dtype=np.float64)

    mw = map_words()
    toks = sorted(w for w in mw if len(w) > 1 and vec(w) is not None)
    X = np.stack([vec(w) for w in toks])
    Xn = X / np.linalg.norm(X, axis=1, keepdims=True)
    mean = Xn.mean(0)
    U, S, Vt = np.linalg.svd(Xn - mean, full_matrices=False)
    P = Vt[:a.dim]
    Y = (Xn - mean) @ P.T
    scale = float(np.abs(Y).max() / 127)
    Q = np.clip(np.round(Y / scale), -127, 127).astype(np.int8)

    prose = collections.Counter()
    for f in prose_files():
        prose.update(words(open(f, encoding='utf-8').read()))
    gl = json.load(open(GLOSSARY))['terms']
    for k in gl:
        prose.update(words(k))
    # 'tenant' words are left out: the bundle's SEC-003 test refuses any key that names a tenant.
    oov = sorted(w for w in prose if w not in mw and 3 <= len(w) <= 16 and 'tenant' not in w and vec(w) is not None)
    expansion = {}
    for w in oov:
        v = vec(w)
        s = Xn @ (v / np.linalg.norm(v))
        best = [(int(j), int(round(float(s[j]) * 100))) for j in np.argsort(-s)[:3] if s[j] >= 0.5]
        if best:
            expansion[w] = best
    out = dict(models=[dict(
        model=f'{MODEL} word vectors, PCA to {a.dim}', model_id=f'spacy-lg-3.8.0-pca{a.dim}', dim=a.dim,
        build_date=datetime.date.today().isoformat(), source='Explosion vectors in en_core_web_lg 3.8.0 (vectors CC0, package MIT)',
        source_sha256=src_sha, inputs=[os.path.relpath(i, ROOT) if os.path.isabs(i) else i for i in inputs],
        tokens=toks, scale=round(scale, 8), vectors=base64.b64encode(Q.tobytes()).decode(),
        # parallel lists, not an object keyed by word: the public-site scan reads object keys as field names
        expansion_words=sorted(expansion), expansion=[expansion[w] for w in sorted(expansion)])])
    json.dump(out, open(OUT, 'w'), separators=(',', ':'), sort_keys=True)
    print(f'{OUT}: {len(toks)} map words x {a.dim}, {len(expansion)} everyday words expanded, {os.path.getsize(OUT)} bytes')


if __name__ == '__main__':
    main()
