"""Generate a lock-based dependency inventory using only installed metadata, offline."""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def license_for(name: str, version: str) -> tuple[str, str]:
    try:
        distribution = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return "未安装该锁定版本，待核发行包", "unavailable"
    if distribution.version != version:
        return "安装版本与锁文件不同，待核", "version_mismatch"
    metadata = distribution.metadata
    value = metadata.get("License-Expression") or metadata.get("License")
    if not value or value.strip().upper() in {"UNKNOWN", "NONE"}:
        values = [
            item.rsplit(" :: ", 1)[-1] for item in metadata.get_all("Classifier", []) if item.startswith("License ::")
        ]
        value = ", ".join(values) or "发行包元数据未声明，待人工核对"
    return value.splitlines()[0][:180].replace("|", "/"), "installed_metadata"


def render(root: Path = ROOT) -> str:
    lock = tomllib.loads((root / "uv.lock").read_text())
    project = tomllib.loads((root / "pyproject.toml").read_text())
    direct = {normalized(re.split(r"[<>=!~;\[]", entry)[0].strip()) for entry in project["project"]["dependencies"]}
    packages = sorted(
        (p for p in lock["package"] if p["name"] != project["project"]["name"]), key=lambda p: (p["name"], p["version"])
    )
    lines = [
        "# 第三方依赖声明",
        "",
        "由 `scripts/gen_third_party.py` 从 uv.lock 生成全部 Python 锁定条目。",
        "Python 许可证仅采自同版本已安装发行包元数据；未安装或元数据缺失会明确标记，未联网补猜。",
        "Web 许可证声明采自 web/package-lock.json 的许可证字段；字段缺失时标为待核发行包。",
        "依赖清单不等于法律合规或参赛代码占比认证。源码行统计见 scripts/count_loc.py。",
        "",
        "## Python 锁定依赖",
        "",
        "| 包 | 锁定版本 | 范围 | 许可证声明 | 元数据依据 | 来源 |",
        "|---|---|---|---|---|---|",
    ]
    for package in packages:
        name, version = package["name"], package["version"]
        license_, evidence = license_for(name, version)
        scope = "直接运行依赖" if normalized(name) in direct else "传递或开发依赖"
        lines.append(
            f"| {name} | {version} | {scope} | {license_} | {evidence} | "
            f"[PyPI](https://pypi.org/project/{name}/{version}/) |"
        )
    lines += [
        "",
        "## 复赛中文 Web 工作台的直接依赖（含构建与测试）",
        "",
        "React/TypeScript 前端位于 web/src/final/，由 Vite 构建，与 FastAPI 组成复赛主入口。",
        "下表包含 web/package.json 的运行与开发直接依赖；完整传递依赖见 web/package-lock.json。",
        "同一前端工程仍保留旧版兼容页面。",
        "",
        "| 包 | 锁定版本 | 许可证声明 | 来源 |",
        "|---|---|---|---|",
    ]
    web = json.loads((root / "web/package.json").read_text())
    web_lock = json.loads((root / "web/package-lock.json").read_text())["packages"]
    for name in sorted(web["dependencies"] | web["devDependencies"]):
        details = web_lock.get("node_modules/" + name, {})
        lines.append(
            f"| {name} | {details.get('version', '未记录')} | {details.get('license', '待核发行包')} "
            f"| [npm](https://www.npmjs.com/package/{name}) |"
        )
    lines += [
        "",
        "## 作用与额外素材",
        "",
        "openJiuwen（sqlite extra）承载 Harness、六角色协作、确认与备选 SwarmFlow；",
        "aiosqlite 支撑 SDK 的异步 SQLite 存储；FastMCP 提供角色工具协议，FastAPI 提供 Web API；",
        "SQLModel 保存业务审计状态。",
        "pdfplumber/PDFium 读取和渲染单据；ReportLab/Pillow 生成合成样例；Pydantic 校验数据契约。",
        "React/ReactDOM、React Query、React Router 和 Lucide 支撑复赛中文 Web 工作台。",
        "TypeScript/Vite/TailwindCSS 用于类型检查、构建和样式；Playwright 用于浏览器验收。",
        "PDF.js、Zustand 保留用于旧版兼容页面。Python 开发包用于静态检查、测试和密钥检测。",
        "",
        "Tesseract 为可选系统 OCR 运行时。中文模型来源为 tesseract-ocr/tessdata_fast，",
        "已记录 revision `87416418657359cb625c412a48b6e1d6d41c29bd`，Apache-2.0；",
        "chi_sim.traineddata SHA256 `a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730`。",
        "下载目录和安装说明见 src/loanreview/extraction/README.md；本脚本不下载运行时、模型或其他素材。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "THIRD_PARTY.md")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.check:
        return int(not args.out.exists() or args.out.read_text() != text)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    print(f"已生成 {args.out}；元数据缺失仍待核对。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
