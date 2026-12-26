"""Install only the fingerprinted public AFDB release into a fresh directory."""
from argparse import ArgumentParser
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from evaluator.cases import digest, read_split

ARCHIVE = "8cd455f7efde4ca6d6ebbfff3695ec48fbce45bb38d45a750667535b41d61d89"
INDEX = "422c7535b5dda03a312faab751d179df859d1d6778cfcd562f7a7f6f62ebdb6d"
META = "ee241b3e218863a1335e2f4dbd30f5916b7ea18fb4fc522acc183cb8dc3b1645"


def check(root):
    if (root.is_symlink() or digest(root / "metadata.json") != META
            or digest(root / "index.sqlite") != INDEX):
        raise ValueError("Unexpected development snapshot")
    _, cases = read_split(root, development_limit=1000)
    if len(cases) != 1000:
        raise ValueError("Incomplete development split")


def install(archive, target):
    if archive.is_symlink() or digest(archive) != ARCHIVE:
        raise ValueError("Wrong AFDB development archive")
    if target.exists():
        check(target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as tmp:
        folder = Path(tmp) / "dev"
        folder.mkdir()
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar:
                path = Path(member.name)
                if path.is_absolute() or ".." in path.parts or not (member.isdir() or member.isfile()):
                    raise ValueError("Unexpected development archive member")
                file = folder / path
                if member.isdir():
                    file.mkdir(exist_ok=True)
                else:
                    with tar.extractfile(member) as stream, file.open("xb") as out:
                        out.write(stream.read())
                    file.chmod(0o644)
        check(folder)
        for directory in (folder, folder / "structures"):
            directory.chmod(0o755)
        folder.rename(target)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    install(Path(__file__).with_name("dev.tar.gz"), args.dest)
    print("Verified 1,000 public AFDB examples")
