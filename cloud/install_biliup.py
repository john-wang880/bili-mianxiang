"""Install only the pinned Linux uploader executable. No login during setup."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import platform
import tarfile
from urllib.request import urlopen

URL = "https://github.com/biliup/biliup-rs/releases/download/v0.2.4/biliupR-v0.2.4-x86_64-linux.tar.xz"
DIGEST = "c0e509424caec2ad5d7c3a049f686d7201891e749e0e7be8a4127232b70bf5d7"


def install():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("此安装器只适用于 Linux x86_64")
    with urlopen(URL, timeout=120) as response:
        data = response.read(100 * 1024 * 1024)
    if sha256(data).hexdigest() != DIGEST:
        raise ValueError("biliup 归档校验失败")
    with tarfile.open(fileobj=BytesIO(data), mode="r:xz") as archive:
        item, = [m for m in archive if m.isfile() and Path(m.name).name == "biliup"]
        binary = archive.extractfile(item).read()
    target = Path(__file__).resolve().parents[1] / "tools/biliup/biliup"
    target.parent.mkdir(exist_ok=True, parents=True)
    temp = target.with_suffix(".new")
    with temp.open("xb") as file:
        file.write(binary)
    os.chmod(temp, 0o755)
    temp.replace(target)
    print("biliup v0.2.4 已校验并安装，未登录或投稿")


if __name__ == "__main__":
    install()

