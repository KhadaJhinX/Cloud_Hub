#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""修 .form-row .input 的 flex-basis 被当成高度用（包在 .field 里时输入框被拉成 220px 高）。"""

import io
import os
import shutil
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TS = time.strftime("%Y%m%d-%H%M%S")

TARGETS = [
    (os.path.join(ROOT, "web", "static", "shop.css"), [
        # 只作用于直接子元素：包在 .field 里的输入框不再把 220px 当成纵向 flex-basis
        (".form-row .input, .form-row .select { flex: 1 1 220px; width: auto; }",
         ".form-row > .input, .form-row > .select { flex: 1 1 220px; width: auto; }\n"
         ".form-row > .field { flex: 1 1 220px; }\n"
         ".form-row > .field > .input, .form-row > .field > .select { flex: 0 0 auto; width: 100%; }"),
        (".form-row .btn, .form-row .input, .form-row .select { flex: 1 1 100%; width: 100%; }",
         ".form-row > .btn, .form-row > .input, .form-row > .select,\n"
         "  .form-row > .field { flex: 1 1 100%; width: 100%; }"),
    ]),
]


def main():
    for path, pairs in TARGETS:
        text = io.open(path, encoding="utf-8").read()
        shutil.copyfile(path, path + ".bak-" + TS)
        for old, new in pairs:
            n = text.count(old)
            if n != 1:
                print("FAIL %s 命中 %d 次：%s" % (os.path.basename(path), n, old[:60]))
                return 1
            text = text.replace(old, new)
        io.open(path, "w", encoding="utf-8", newline="\n").write(text)
        print("OK %s（%d 处）" % (os.path.basename(path), len(pairs)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
