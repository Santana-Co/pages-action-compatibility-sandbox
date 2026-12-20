import hashlib
import os
import pathlib
import sys
import tarfile
import time
import urllib.request

BASE = "https://santana-co.github.io/pages-action-compatibility-sandbox/"
ALIASES = ("app.js", "config.js", "logic.js", "report.js", "theme.js", "styles.css", "report.css")
PAGES = ("index.html", "ato-guide.html", "privacy.html", "report.html")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def payload(mode):
    assets = {}
    old, new = {}, {}
    for name in ALIASES:
        stem, ext = name.rsplit(".", 1)
        def content(generation):
            if ext == "css":
                return f"/* synthetic {name} {generation} */\n".encode()
            return f"// synthetic {name} {generation}\n".encode()
        legacy = content("legacy")
        candidate = content("candidate") if name in ("app.js", "styles.css", "report.js") else legacy
        assets[name] = legacy
        for version, data in ((old, legacy), (new, candidate)):
            fingerprint = f"assets/{stem}.{digest(data)}.{ext}"
            version[name] = fingerprint
            assets[fingerprint] = data
    selected = new if mode == "release" else old
    for page in PAGES:
        tags = [f'<link rel="stylesheet" href="{selected[n]}">' for n in ("styles.css", "report.css")]
        tags += [f'<script src="{selected[n]}" defer></script>' for n in ALIASES if n.endswith(".js")]
        assets[page] = (f'<!doctype html>\n<html><head><meta name="robots" content="noindex,nofollow"><title>Pages sandbox {mode}</title>'
                        + "".join(tags) + f'</head><body><h1>Synthetic {mode} {page}</h1></body></html>\n').encode()
    assert len(assets) == 21
    return assets

def manifest(items):
    return "".join(f"{digest(items[p])}  ./{p}\n" for p in sorted(items)).encode()

def expected(mode, approved):
    items = payload(mode)
    assert digest(manifest(items)) == approved, "fixture manifest mismatch"
    print(f"{mode}: approved manifest {approved}; {len(items)} files")
    return items

def build(mode, approved, target):
    items = expected(mode, approved)
    root = pathlib.Path(target)
    for path, data in items.items():
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    actual = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert items == actual
    print("Build integrity verified")

def archive(mode, approved, path):
    items = expected(mode, approved)
    actual = {}
    with tarfile.open(path, "r:*") as tar:
        for member in tar:
            if member.isdir():
                continue
            name = member.name.removeprefix("./")
            assert member.isfile() and name in items and name not in actual, name
            actual[name] = tar.extractfile(member).read()
    assert actual == items, "retrieved archive differs from approved fixture"
    print("Retrieved github-pages artifact.tar: all 21 files and SHA-256 values match")

def live(mode, approved):
    items = expected(mode, approved)
    for attempt in range(12):
        try:
            for path, data in items.items():
                token = f'{os.environ.get("GITHUB_RUN_ID", "local")}-{attempt}'
                url = BASE + path + "?verify=" + token
                with urllib.request.urlopen(urllib.request.Request(url, headers={"Cache-Control": "no-cache"}), timeout=15) as response:
                    assert response.status == 200 and response.url == url, path
                    assert response.read() == data, f"published mismatch: {path}"
            print(f"Published {mode}: all 21 files match approved fixture")
            return
        except Exception as error:
            print(f"Verification attempt {attempt+1}: {error}", flush=True)
            if attempt == 11:
                raise
            time.sleep(10)

if __name__ == "__main__":
    operation, mode, *args = sys.argv[1:]
    if operation == "hash":
        print(digest(manifest(payload(mode))))
    else:
        assert mode in ("release", "rollback")
        {"build": build, "archive": archive, "live": live}[operation](mode, *args)
