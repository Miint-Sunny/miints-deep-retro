#!/usr/bin/env python3
"""给审查者准备一份独立的项目副本，内容与当前提交一致，几乎不占用额外空间。

  python3 copy_project.py <仓库> <副本位置> [--with node_modules ...]

- Git 历史由本地 git clone 共用。
- 当前文件和 --with 指定的依赖目录与原项目共用数据，任何一方修改后才单独保存（macOS 的 APFS）。
  文件系统不支持时改为普通复制，并在输出中写明。
- 原项目中未提交的改动和未跟踪的文件（例如 .env）不会进入副本。
- 副本不能推送：origin 的推送地址已停用，仍可查看原仓库的其他分支。
"""
import argparse
import ctypes
import os
import shutil
import subprocess
import sys
from pathlib import Path

CLONE_NOFOLLOW = 1
try:
    _clonefile = ctypes.CDLL(None, use_errno=True).clonefile
except AttributeError:  # 只有 macOS 提供
    _clonefile = None


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True).stdout


def share(src, dst):
    """与原文件共用数据，成功返回 True。改用普通复制时返回 False。"""
    if _clonefile and _clonefile(os.fsencode(src), os.fsencode(dst), CLONE_NOFOLLOW) == 0:
        return True
    shutil.copy2(src, dst, follow_symlinks=False)
    return False


def share_tree(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    flags = ["-Rc"] if sys.platform == "darwin" else ["-R", "--reflink=auto"]
    subprocess.run(["cp", *flags, str(src), str(dst)], check=True)


def main():
    p = argparse.ArgumentParser(description="给审查者准备一份独立、省空间的项目副本")
    p.add_argument("repo", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--with", dest="deps", nargs="+", default=[], metavar="目录", help="一起复制的依赖目录，写相对仓库根目录的路径")
    a = p.parse_args()

    if a.dest.exists():
        sys.exit(f"副本位置已存在：{a.dest}")
    try:
        repo = Path(os.fsdecode(git(a.repo, "rev-parse", "--show-toplevel").rstrip(b"\n")))
        git(repo, "rev-parse", "--verify", "HEAD")
    except subprocess.CalledProcessError as e:
        sys.exit(f"不是 Git 仓库，或还没有提交：{a.repo}\n{e.stderr.decode(errors='replace').strip()}")
    # 绝对路径和 .. 会写到副本以外，符号链接会让副本和原项目指向同一个目录
    outside = [d for d in a.deps if Path(d).is_absolute() or ".." in Path(d).parts or not (repo / d).resolve().is_relative_to(repo.resolve())]
    if outside:
        sys.exit("依赖目录要写仓库内的相对路径，不能指向仓库以外：" + "、".join(outside))
    linked = [d for d in a.deps if any((repo / x).is_symlink() for x in (Path(d), *Path(d).parents))]
    if linked:
        sys.exit("依赖目录是符号链接，复制后仍会改到原目录，请省略：" + "、".join(linked))
    missing = [d for d in a.deps if not (repo / d).is_dir()]
    if missing:
        sys.exit("依赖目录不存在：" + "、".join(missing))

    dest = a.dest.absolute()
    dest.parent.mkdir(parents=True, exist_ok=True)
    git(repo, "clone", "-q", "--no-checkout", str(repo), str(dest))
    git(dest, "remote", "set-url", "--push", "origin", "disabled")

    shared = copied = 0
    for name in filter(None, git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD").split(b"\0")):
        src, dst = repo / os.fsdecode(name), dest / os.fsdecode(name)
        if not (src.is_symlink() or src.is_file()):  # 子模块，或工作区里已删除
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if share(src, dst):
            shared += 1
        else:
            copied += 1
    # Git LFS 的文件存放在单独的目录，克隆时不会带上。不先共用，下面的 reset 会再存一份
    common = Path(os.fsdecode(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").rstrip(b"\n")))
    if (common / "lfs" / "objects").is_dir():
        share_tree(common / "lfs" / "objects", dest / ".git" / "lfs" / "objects")
    # 与提交不同的文件（原项目改过、删过的）在这里恢复成提交时的内容，相同的不会重写
    git(dest, "reset", "-q")
    git(dest, "reset", "-q", "--hard")

    for d in a.deps:
        share_tree(repo / d, dest / d)

    head = git(dest, "rev-parse", "--short", "HEAD").decode().strip()
    print(f"已建立副本：{dest}（{head}）")
    print(f"共用数据的文件 {shared} 个，普通复制的文件 {copied} 个" + ("（此文件系统不支持共用，会占用空间）" if copied and not shared else ""))
    if a.deps:
        print("已复制依赖：" + "、".join(a.deps))


if __name__ == "__main__":
    main()
