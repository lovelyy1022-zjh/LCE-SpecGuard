"""Recover or verify the frozen source cohort through GitHub commit archives."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import ZipFile

from fresh_staged import check, digest, entries, projects, verify_links


def members(row, raw):
    verify_links(row)
    with ZipFile(BytesIO(raw)) as z:
        check(z.comment == row["commit"].encode("ascii"), "wrong commit")
        names = {}
        for item in z.infolist():
            key = item.filename.partition("/")[2]
            check(key not in names, "ambiguous archive")
            names[key] = item
        payload = {}
        for name, source in entries(row):
            item = names[source["path"]]
            check(0 < item.file_size <= 4_000_000, "invalid size")
            content = z.read(item)
            check(digest(content) == source["sha256"], "changed archive member")
            payload[name] = content
        return payload


def download(row):
    verify_links(row)
    url = f"https://codeload.github.com/{row['repo']}/zip/{row['commit']}"
    cmd = ["curl", "--disable", "--proto", "=https", "--fail", "--silent", "--show-error",
           "--retry", "2", "--connect-timeout", "9", "--max-time", "40",
           "--max-filesize", "22000000", "--url", url]
    return members(row, subprocess.run(cmd, check=True, stdout=subprocess.PIPE, timeout=140).stdout)


def recover(folder, verify_only):
    def get(row):
        files = download(row)
        board = folder / row["id"]
        if not verify_only:
            board.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            path = board / name
            if not verify_only and not path.exists():
                with path.open("xb") as target:
                    target.write(content)
            check(path.read_bytes() == content, "local file differs")
        return len(files)

    with ThreadPoolExecutor(4) as pool:
        return sum(pool.map(get, projects()))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--verify-only", action="store_true")
    args = p.parse_args()
    print("verified files", recover(args.folder, args.verify_only))
