"""Compare native-size screenshots from two P7-09 runs. Offline only."""

import hashlib
import json
import sys
from html import escape
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path("artifacts/p709")
CARDS = [
    ("2-52", "home-1440", "桌面工作台", "侧栏与任务统计、最近任务、最近失败"),
    ("3-120", "run", "运行证据", "失败步骤、断言与运行附件"),
    ("2-287", "home-390", "移动工作台", "项目与环境、两列指标、首屏操作"),
    ("5-101", "plan", "计划结果面板", "来源、汇总、顺序和实际运行链接"),
    ("", "home-1280", "工作台 1280", "衍生尺寸"),
    ("", "home-1024", "工作台 1024", "衍生尺寸"),
    ("", "chart", "任务分布", "填充条由零面积恢复为可见"),
    ("", "long", "长项目名", "窄屏选择器与入口"),
    ("2-335", "error", "交互状态", "下列各状态按实际组件分别复核，原稿为组件集合"),
    ("", "role", "角色定位", "可访问名称必填与提交禁用"),
    ("", "projects", "项目查找", "搜索范围及分页反馈"),
    ("", "keyboard", "全局搜索", "Tab 与 Shift+Tab 在浮层内循环"),
    ("", "focus", "键盘焦点", "Esc 返回触发器，2px 焦点环"),
    ("", "empty", "无任务", "任务计数与引导"),
    ("", "loading", "正在加载", "请求返回前的占位"),
    ("", "storage", "偏好存储异常", "会话提示与主题切换"),
    ("", "editor", "脚本编辑器", "深色背景、切换时保留输入"),
]


def diff(a, b, output=None):
    with Image.open(a) as one, Image.open(b) as two:
        assert one.size == two.size, (a, b, one.size, two.size)
        delta = np.abs(
            np.array(one.convert("RGB"), dtype=np.int16)
            - np.array(two.convert("RGB"), dtype=np.int16)
        )
    mask = delta.max(axis=2) > 16
    if output:
        Image.fromarray(
            np.where(
                mask[:, :, None],
                np.array([247, 95, 47], dtype=np.uint8),
                np.array([32, 35, 40], dtype=np.uint8),
            )
        ).save(output)
    return round(float(mask.mean() * 100), 3)


def picture(path, label):
    src = escape(path.relative_to(ROOT).as_posix())
    return f'<figure><figcaption>{label}</figcaption><a href="{src}"><img loading="lazy" src="{src}" alt="{label}"></a></figure>'


def compare(before, after):
    assert (before / "fixture.json").read_bytes() == (
        after / "fixture.json"
    ).read_bytes()
    directory = after / "diff"
    directory.mkdir(exist_ok=True)
    rows = []
    parts = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>P7-09 视觉回归</title>
<style>body{font:15px/1.65 system-ui,"Microsoft YaHei";color:#2b2621;background:#f7f3ea;margin:3vw}
h1,h2,p{margin:6px 0}section{padding:22px 0;border-top:1px solid #d8caba;margin-top:24px}
div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:14px}
figure{margin:0;min-width:0}img{display:block;max-width:100%;max-height:540px;border:1px solid #ded3c2;border-radius:6px}
a,summary{cursor:pointer;color:#944321}figcaption{padding:7px 0;font-weight:600}summary{padding:7px}</style>
<h1>P7-09 · 视觉回归</h1><p>点击查看原尺寸。橙色表示同一位置 RGB 任一通道相差超过 16。比例描述变化面积，包含字体和文案差异，不作为通过率。</p>"""
    ]
    for node, key, title, note in CARDS:
        name = key + ".png"
        old, new = before / name, after / name
        if key == "plan":
            # An isolated recapture keeps fractional-clip originals intact.
            for folder in (before, after):
                if not (folder / "panel" / name).exists():
                    continue
                assert (folder / "panel/fixture.json").read_bytes() == (
                    folder / "fixture.json"
                ).read_bytes()
                if folder == before:
                    old = folder / "panel" / name
                else:
                    new = folder / "panel" / name
        ref = ROOT / "figma" / (node + ".png")
        row = {"node": node, "key": key, "change": diff(old, new, directory / name)}
        heading = f"<section><h2>{node.replace('-', ':')} {title}</h2><p>{note} · 改动面积 {row['change']}%</p>"
        images = picture(ref, "Figma") if node else ""
        images += picture(old, "改前") + picture(new, "修复后")
        masks = picture(directory / name, "前后差异")
        if node and node != "2-335":
            row["old_vs_design"] = diff(ref, old, directory / ("old-" + name))
            row["new_vs_design"] = diff(ref, new, directory / ("new-" + name))
            masks += picture(
                directory / ("old-" + name), f"改前与设计 {row['old_vs_design']}%"
            )
            masks += picture(
                directory / ("new-" + name), f"修复后与设计 {row['new_vs_design']}%"
            )
        rows.append(row)
        parts.append(
            heading
            + "<div>"
            + images
            + "</div><details><summary>查看像素差异</summary><div>"
            + masks
            + "</div></details></section>"
        )
    matrix = json.loads((after / "matrix.json").read_text(encoding="utf-8"))
    routes = list(dict.fromkeys(x["route"] for x in matrix))
    parts.append(
        "<section><h2>路由抽查截图</h2><p>浅色首屏，未提供数据的接口可能显示加载、空态或错误反馈。各宽度和主题的布局结果见矩阵。</p>"
    )
    for i, route in enumerate(routes):
        views = ""
        for w in (1440, 390):
            f = f"route-{i}-{w}-light.png"
            ratio = diff(before / f, after / f)
            rows.append({"route": route, "width": w, "change": ratio})
            views += picture(before / f, f"{w} 改前") + picture(
                after / f, f"{w} 修复后 · 变化 {ratio}%"
            )
        parts.append(
            f"<details><summary>{escape(route)}</summary><div>{views}</div></details>"
        )
    parts.append("</section></html>")
    (after / "diff.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (ROOT / (after.name + "-review.html")).write_text(
        "\n".join(parts), encoding="utf-8"
    )
    files = [
        p
        for folder in (before, after, ROOT / "figma")
        for p in sorted(folder.rglob("*"))
        if p.suffix in {".json", ".png", ".zip"}
    ]
    (after / "sha256.txt").write_text(
        "".join(
            hashlib.sha256(p.read_bytes()).hexdigest()
            + "  "
            + p.relative_to(ROOT).as_posix()
            + "\n"
            for p in files
        ),
        encoding="utf-8",
    )
    print(len(rows), "comparisons", len(files), "files", rows[:4])


if __name__ == "__main__":
    compare(ROOT / sys.argv[1], ROOT / sys.argv[2])
