"""Build review-only upstream diffs; never modify an installed SDK or Git index."""

from __future__ import annotations

import argparse
import difflib
import hashlib
from pathlib import Path

REVISION = "585bc7bc02f9cae1fe8b3819106ec8ed2b76b106"
SKILL = "openjiuwen/harness/tools/skills/skill_tool.py"
OTLP = "openjiuwen/extensions/observability/otlp_codec.py"
HASHES = {
    SKILL: "41f03cd2983c485153f5710eb3aec09f29f1a195ee667114d28f54886ad4688b",
    OTLP: "f71d20209ac15eb1a37ba52cc677c4340844c976da7674c3a3f40564d01fdf36",
}


def replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError("Candidate base no longer matches the reviewed revision")
    return source.replace(old, new, 1)


def skill_candidate(source: str) -> str:
    source = replace_once(source, "        operation: SysOperation,", "        operation: Optional[SysOperation],")
    source = replace_once(source, "        enable_read_image_multimodal: bool | Callable[[], bool] = True,\n",
                          "        enable_read_image_multimodal: bool | Callable[[], bool] = True,\n"
                          "        readonly_skill_contents: Optional[Dict[str, str]] = None,\n")
    source = replace_once(source, "            get_skills: Callable that returns current enabled skills.\n",
                          "            get_skills: Callable that returns current enabled skills.\n"
                          "            readonly_skill_contents: Explicit host snapshots of enabled SKILL.md bodies.\n"
                          "                Used only without SysOperation; no file or directory reads are performed.\n")
    source = replace_once(source, "        self.get_skills = get_skills\n",
                          "        self.get_skills = get_skills\n"
                          "        self._readonly_skill_contents = dict(readonly_skill_contents or {})\n")
    old = '''            file_path = str(Path(skill.directory) / relative_file_path)
            read_file_result = await self.operation.fs().read_file(file_path)
            if read_file_result.code != 0:
                return ToolOutput(
                    success=False,
                    error=read_file_result.message
                )

            skill_file_content = read_file_result.data.content'''
    new = '''            if self.operation is None:
                if relative_file_path != "SKILL.md":
                    return ToolOutput(success=False, error="Read-only skill snapshots only expose SKILL.md")
                skill_file_content = self._readonly_skill_contents.get(skill.name)
                if not isinstance(skill_file_content, str):
                    return ToolOutput(success=False, error="No explicit read-only snapshot for this enabled skill")
            else:
                file_path = str(Path(skill.directory) / relative_file_path)
                read_file_result = await self.operation.fs().read_file(file_path)
                if read_file_result.code != 0:
                    return ToolOutput(success=False, error=read_file_result.message)
                skill_file_content = read_file_result.data.content'''
    source = replace_once(source, old, new)
    return replace_once(source, "            layout = await asyncio.to_thread(\n",
                        "            layout = {} if self.operation is None else await asyncio.to_thread(\n")


def otlp_candidate(source: str) -> str:
    source = replace_once(source,
                          "from opentelemetry.exporter.otlp.proto.common._internal.trace_encoder import encode_spans\n",
                          "")
    helper = '''def _encode_spans(spans: list[ReadableSpan]) -> Any:
    # The exporter is an optional dependency; importing agent_teams should not require it.
    try:
        from opentelemetry.exporter.otlp.proto.common._internal.trace_encoder import encode_spans
    except ModuleNotFoundError as exc:
        if exc.name and exc.name.startswith("opentelemetry.exporter"):
            raise ModuleNotFoundError(
                "OTLP encoding requires openjiuwen[observability]; install that extra before exporting spans"
            ) from exc
        raise
    return encode_spans(spans)


'''
    source = replace_once(source, "def _encode_readable_span(span: ReadableSpan) -> bytes:\n",
                          helper + "def _encode_readable_span(span: ReadableSpan) -> bytes:\n")
    if source.count("request = encode_spans([span])") != 2:
        raise ValueError("Unexpected codec call sites")
    return source.replace("request = encode_spans([span])", "request = _encode_spans([span])")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--patches", required=True, type=Path)
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("Candidate output must be a fresh directory; never overwrite an installed SDK")
    for index, (path, transform) in enumerate(((SKILL, skill_candidate), (OTLP, otlp_candidate)), start=1):
        raw = (args.upstream / path).read_bytes()
        if hashlib.sha256(raw).hexdigest() != HASHES[path]:
            raise ValueError(f"Base SHA256 mismatch: {path}")
        before = raw.decode()
        after = transform(before)
        target = args.out / path
        if target.resolve() == (args.upstream / path).resolve():
            raise ValueError("Candidate output must not overwrite the upstream snapshot")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(after)
        args.patches.mkdir(parents=True, exist_ok=True)
        diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                          fromfile=f"a/{path}", tofile=f"b/{path}"))
        name = "readonly-skill-snapshot" if index == 1 else "lazy-otlp-codec-import"
        (args.patches / f"{index:04d}-{name}.patch").write_text(diff)
        print(f"{path}: {hashlib.sha256(after.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
