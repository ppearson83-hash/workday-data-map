"""Fetch the published ISO 20022 schemas the engine validates against, outside the repository's own files (FIN-012).

The ISO 20022 terms let anyone use the message definitions, but do not say plainly that a copy may be redistributed,
so no schema file is committed (security/rights/register.csv, F-ISO20022-SCHEMAS). This script downloads a pinned
package that ships the unmodified schema, checks the package and the schema against the hashes below, and writes the
schema next to this file, where git ignores it. engine/ie/validate.py checks the hash again before every use.

    python3 engine/schemas/iso20022/fetch.py      (CI runs it before the engine tests)
"""
import hashlib, io, os, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = 'sepaxml==2.7.0'
WHEEL_SHA256 = '6644f695c66c2bf8f49065d4d7b0814da42140d03292131ec08e09798ad07b5d'
SCHEMAS = {   # file name: (path inside the wheel, sha256 of the schema as ISO 20022 publishes it)
    'pain.001.001.09.xsd': ('sepaxml/schemas/pain.001.001.09.xsd',
                            'de038b373e47b0077b1832ddd81f4b2f1eb25d35721f62da1e38b7f5a09fda24'),
}


def main():
    with tempfile.TemporaryDirectory() as d:
        req = os.path.join(d, 'req.txt')
        open(req, 'w').write(f'{PACKAGE} --hash=sha256:{WHEEL_SHA256}\n')
        subprocess.run([sys.executable, '-m', 'pip', 'download', '--quiet', '--no-deps', '--only-binary=:all:',
                        '--require-hashes', '-r', req, '-d', d], check=True)
        wheel = next(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.whl'))
        with zipfile.ZipFile(wheel) as z:
            for name, (inner, want) in SCHEMAS.items():
                data = z.read(inner)
                if hashlib.sha256(data).hexdigest() != want:
                    sys.exit(f'{name}: sha256 does not match the pinned schema; not written')
                open(os.path.join(HERE, name), 'wb').write(data)
                print(f'{name}: written, sha256 {want[:12]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
