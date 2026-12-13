"""Offline recovery from verified GitHub Release assets. Python >=3.11."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path, PurePosixPath
import zipfile

PIN = "7ec3e47e868b075a896a4f5ef782497e3b9c15a67fc3ece86f348620c74e4886"


def restore(source, output):
    manifest = (source / "manifest.json").read_bytes()
    if sha256(manifest).hexdigest() != PIN:
        raise ValueError("清单校验失败")
    meta = json.loads(manifest)
    if output.exists():
        raise FileExistsError("请选择不存在的恢复路径")
    output.mkdir(parents=True)
    found = set()
    for name, info in meta["packs"].items():
        with (source / name).open("rb") as f:
            if file_digest(f, "sha256").hexdigest() != info["sha256"] or f.tell() != info["bytes"]:
                raise ValueError(name)
            with zipfile.ZipFile(f) as z:
                for member in z.infolist():
                    key = member.filename
                    path = PurePosixPath(key)
                    if (key in found or path.is_absolute() or ".." in path.parts or "\\" in key
                            or ":" in key or path.parts[0] not in ("project", "review")):
                        raise ValueError("非法路径")
                    target = (output / key).resolve()
                    if output.resolve() not in target.parents:
                        raise ValueError("越界路径")
                    blob = z.read(member)
                    if [name, len(blob), sha256(blob).hexdigest()] != meta["files"].get(key):
                        raise ValueError("内容与清单不符")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as out:
                        out.write(blob)
                    with target.open("rb") as check:
                        if file_digest(check, "sha256").hexdigest() != meta["files"][key][2]:
                            raise ValueError("写入后校验失败")
                    found.add(key)
    if found != set(meta["files"]):
        raise ValueError("缺失文件")
    print(f"已恢复并逐文件校验 {len(found)} 份文件。历史配置开启自动投稿，恢复副本只用于查阅。")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="存放全部 ZIP 和 manifest.json 的目录")
    p.add_argument("output", type=Path, help="新的恢复目录")
    args = p.parse_args()
    restore(args.source, args.output)

