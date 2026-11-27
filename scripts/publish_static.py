"""将构建产物复制到已克隆的发布仓库，保留上一版快照供缓存中的页面使用。"""

import json
import os
import shutil
import sys


def publish(source, target):
    with open(os.path.join(source, "snapshot", "meta.json"), encoding="utf-8") as fh:
        revision = json.load(fh)["revision"]
    versions = os.path.join(target, "snapshot", "v")
    old_revision = None
    try:
        with open(os.path.join(target, "snapshot", "meta.json"), encoding="utf-8") as fh:
            old_revision = json.load(fh).get("revision")
    except (OSError, ValueError):
        pass
    # 仅替换已知发布文件，保留 .git、工作流和自定义域名配置。
    for name in ("index.html", "detail.html", "config.js", "_headers", "_worker.js", ".nojekyll"):
        shutil.copy2(os.path.join(source, name), os.path.join(target, name))
    for name in ("css", "js"):
        dst = os.path.join(target, "static", name)
        if os.path.isdir(dst):
            shutil.rmtree(dst)
        shutil.copytree(os.path.join(source, "static", name), dst)
    os.makedirs(versions, exist_ok=True)
    for name in os.listdir(versions):
        if name not in (revision, old_revision):
            shutil.rmtree(os.path.join(versions, name))
    dest = os.path.join(versions, revision)
    if not os.path.exists(dest):
        shutil.copytree(os.path.join(source, "snapshot", "v", revision), dest)
    # 元数据最后复制：每个版本目录一旦发布就不再修改。
    shutil.copy2(os.path.join(source, "snapshot", "meta.json"),
                 os.path.join(target, "snapshot", "meta.json"))


if __name__ == "__main__":
    publish(sys.argv[1], sys.argv[2])
