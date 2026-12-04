"""Generate GitHub Release notes and attachments from a built fnOS package."""

import argparse
import hashlib
import re
import shutil
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def parse_manifest(text):
    fields = {}
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if separator and not name.lstrip().startswith("#"):
            fields[name.strip()] = value.strip().strip('"')
    return fields


def prepare_release(package, output):
    source = parse_manifest((ROOT / "fn-app-scheduler" / "manifest").read_text(encoding="utf-8"))
    with tarfile.open(package) as archive:
        member = archive.getmember("manifest")
        if not member.isfile() or member.size > 16 * 1024:
            raise ValueError("无法读取安装包清单")
        with archive.extractfile(member) as stream:
            built = parse_manifest(stream.read().decode("utf-8"))

    appname = source["appname"]
    version = source["version"]
    os_version = source["os_min_version"]
    if not re.fullmatch(r"[a-z0-9-]+", appname) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("源码清单的应用标识或版本号格式有误")
    for field in ("appname", "version", "os_min_version"):
        if built.get(field) != source[field]:
            raise ValueError(f"安装包的 {field} 与源码清单不一致")

    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sections = dict(section.split("\n", 1) for section in re.split(r"(?m)^## ", changelog)[1:])
    changes = sections.get(version, "").strip()
    if not changes:
        raise ValueError(f"更新记录缺少 {version} 的变更")

    filename = f"{appname}-{version}.fpk"
    notes = f"""# {source["display_name"]} v{version}

## 本版本变更

{changes}

## 安装与升级

需要 fnOS {os_version} 或更新版本，以及应用中心中的 Python 3.12。
下载 FPK，在飞牛应用中心选择「手动安装」。

## 下载文件

- `{filename}` 飞牛安装包
- `{filename}.sha256` 安装包校验文件
"""
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / filename
    if package.resolve() != artifact.resolve():
        shutil.copyfile(package, artifact)
    with artifact.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    (output / f"{filename}.sha256").write_text(
        f"{checksum}  {filename}\n", encoding="ascii", newline="\n",
    )
    (output / f"release-v{version}.md").write_text(notes, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    try:
        prepare_release(args.package, args.output)
    except (KeyError, OSError, ValueError, tarfile.TarError) as error:
        parser.exit(1, f"{error}\n")
    print(f"发布文件已生成：{args.output.resolve()}")


if __name__ == "__main__":
    main()
