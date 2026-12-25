"""Download the public datasets into data/raw/ and check every file against the checksum its repository publishes.

    python scripts/download_data.py                    # everything that is public
    python scripts/download_data.py crest ceew camsl   # only these

Interrupted downloads continue where they stopped, and files that were checked before are skipped. Four datasets need
an account or a request of your own (docs/DATA.md says where to put them): cer, reconsl, precon, delm_za.
"""
import argparse
import csv
import hashlib
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pvs.paths import CONFIGS, RAW  # noqa: E402

FIGSHARE = "https://api.figshare.com/v2"
MENDELEY = "https://data.mendeley.com/public-api/datasets/cmpsyncmmk/files?folder_id=root&version=1"


def listed(dataset):
    """[(path under data/raw/<dataset>, url, algorithm, checksum)] from configs/downloads.tsv."""
    with open(CONFIGS / "downloads.tsv") as handle:
        return [(r["file"], r["url"], "md5", r["md5"]) for r in csv.DictReader(handle, delimiter="\t") if r["dataset"] == dataset]


def ecd_uy():
    """Total consumption and customer table of ECD-UY; the collection's single water heaters and appliances are not used."""
    files = []
    for article in requests.get(f"{FIGSHARE}/collections/5428608/articles?page_size=100", timeout=120).json():
        if not article["title"].upper().startswith(("EWH", "DEC", "DWC")):
            detail = requests.get(f"{FIGSHARE}/articles/{article['id']}", timeout=120).json()
            files += [(f"thc/{f['name']}", f["download_url"], "md5", f["computed_md5"]) for f in detail["files"]]
    return files


def camsl():
    found = [(f["filename"], f["content_details"]) for f in requests.get(MENDELEY, timeout=120).json()]
    return [(name, c["download_url"], "sha256", c["sha256_hash"]) for name, c in found]


SOURCES = {**{d: (lambda d=d: listed(d)) for d in ("crest", "emarc", "ideal", "ceew", "minigrid", "goiener")},
           "ecd_uy": ecd_uy, "camsl": camsl}


def checksum(path, algorithm):
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, algorithm).hexdigest()


def fetch(folder, name, url, algorithm, expected):
    """True when the file is there and right. '-' as checksum: the repository publishes none."""
    path, marker = folder / name, folder / f"{name}.ok"
    if marker.exists():
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    for attempt in range(5):
        try:
            have = partial.stat().st_size if partial.exists() else 0
            with requests.get(url, headers={"Range": f"bytes={have}-"} if have else {}, stream=True, timeout=600) as reply:
                if reply.status_code != 416:                    # 416: the partial file is already complete
                    reply.raise_for_status()
                    with open(partial, "ab" if reply.status_code == 206 else "wb") as out:
                        for block in reply.iter_content(1 << 22):
                            out.write(block)
            if expected != "-" and checksum(partial, algorithm) != expected:
                partial.unlink()
                raise OSError("wrong checksum")
            partial.rename(path)
            marker.touch()
            print(f"ok      {folder.name}/{name}  ({path.stat().st_size / 1e6:.1f} MB)", flush=True)
            return True
        except (OSError, requests.RequestException) as e:
            print(f"retry   {folder.name}/{name}: {e}", flush=True)
            time.sleep(10 * (attempt + 1))
    print(f"FAILED  {folder.name}/{name}", flush=True)
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("datasets", nargs="*", metavar="dataset", help=f"any of: {', '.join(SOURCES)} (default: all)")
    a = ap.parse_args()
    if set(a.datasets) - set(SOURCES):
        ap.error(f"not one of {', '.join(SOURCES)}: {', '.join(sorted(set(a.datasets) - set(SOURCES)))}")
    good = [fetch(RAW / d, *file) for d in a.datasets or SOURCES for file in SOURCES[d]()]
    print(f"{sum(good)} of {len(good)} files are complete")
    return 0 if all(good) else 1


if __name__ == "__main__":
    sys.exit(main())
