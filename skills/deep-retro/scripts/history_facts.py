#!/usr/bin/env python3
"""从 git 记录里列出三样事实：改动最多、反复修、总是一起改的文件。只读。

用法：python3 history_facts.py <仓库> [--since 6.months] [--exclude 'data/*'] [--top 20]
"""
import argparse
import fnmatch
import itertools
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

SKIP = [
    "*.lock", "*lock.json", "*lock.yaml", "*.min.*", "*.map", "*.svg", "*.png", "*.jpg",
    "*.jpeg", "*.webp", "*.gif", "*.ico", "*.pdf", "*.woff*", "*.ttf", "dist/*", "build/*",
    "vendor/*", "node_modules/*", "*/node_modules/*", "*/dist/*", "*/build/*", "*/vendor/*",
]
FIX = re.compile(r"\bfix|\bbug|hotfix|regress|修|补丁|纠正", re.I)
UNDO = re.compile(r"\brevert|roll ?back|撤回|撤销|回退|改回|恢复", re.I)
WIDE = 30  # 一次动了这么多文件的提交，多半是整体格式化或搬家，不算「一起改」


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", repo, "-c", "core.quotepath=off", *args],
        capture_output=True, text=True, errors="replace",
    )
    if result.returncode:
        sys.exit(f"git 报错：{result.stderr.strip()}")
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("--since", help="只看这之后的提交，例如 6.months；默认全部")
    parser.add_argument("--exclude", action="append", default=[], help="不看的路径，可以写多次")
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args()

    skip = SKIP + args.exclude
    tracked = {
        path for path in git(args.repo, "ls-files", "-z").split("\0")
        if path and not any(fnmatch.fnmatch(path, pattern) for pattern in skip)
    }
    log_args = ["log", "--no-merges", "--name-only", "--format=%x1e%h%x1f%as%x1f%s"]
    if args.since:
        log_args.append(f"--since={args.since}")

    changes, fixes, pairs = Counter(), defaultdict(list), Counter()
    undos, dates, total = [], [], 0
    for block in git(args.repo, *log_args).split("\x1e")[1:]:
        head, _, body = block.partition("\n")
        commit, date, subject = head.split("\x1f", 2)
        files = sorted({line for line in body.splitlines() if line in tracked})
        total += 1
        dates.append(date)
        if UNDO.search(subject):
            undos.append(f"{commit} {date} {subject}")
        changes.update(files)
        if FIX.search(subject):
            for path in files:
                fixes[path].append(f"{commit} {date} {subject}")
        if 1 < len(files) <= WIDE:
            pairs.update(itertools.combinations(files, 2))

    if not total:
        sys.exit("这个范围里没有提交")

    def lines(path):
        try:
            with open(os.path.join(args.repo, path), "rb") as handle:
                return sum(1 for _ in handle)
        except OSError:
            return 0

    print(f"提交 {total} 次，{min(dates)} 到 {max(dates)}。只统计现在还在的文件；改过名的从改名后算起。\n")

    print("## 改动最多\n\n| 文件 | 改动次数 | 行数 |\n|---|---|---|")
    ranked = sorted(changes, key=lambda path: -changes[path])[:args.top]
    for path in ranked:
        print(f"| {path} | {changes[path]} | {lines(path)} |")

    print("\n## 反复修（提交说明里写着修的，三次以上）\n")
    repeated = sorted((p for p in fixes if len(fixes[p]) >= 3), key=lambda p: -len(fixes[p]))
    for path in repeated[:args.top]:
        print(f"- {path}：{len(fixes[path])} 次")
        for entry in fixes[path][:6]:
            print(f"  - {entry}")
    if not repeated:
        print("没有。提交说明写得简略时，这一项不准。")

    print("\n## 总是一起改（一起改 4 次以上，且占较少那个文件改动的一半以上）\n")
    together = [
        (count, a, b) for (a, b), count in pairs.items()
        if count >= 4 and count / min(changes[a], changes[b]) >= 0.5
    ]
    for count, a, b in sorted(together, reverse=True)[:args.top]:
        print(f"- {a} 和 {b}：{count} 次（各改过 {changes[a]}、{changes[b]} 次）")
    if not together:
        print("没有。")

    print("\n## 撤回或恢复过的提交\n")
    print("\n".join(f"- {entry}" for entry in undos[:args.top]) or "没有。")


if __name__ == "__main__":
    main()
