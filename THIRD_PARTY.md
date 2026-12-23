# 第三方依赖声明

由 `scripts/gen_third_party.py` 从 uv.lock 生成全部 Python 锁定条目。
Python 许可证仅采自同版本已安装发行包元数据；未安装或元数据缺失会明确标记，未联网补猜。
Web 许可证声明采自 web/package-lock.json 的许可证字段；字段缺失时标为待核发行包。
依赖清单不等于法律合规或参赛代码占比认证。源码行统计见 scripts/count_loc.py。

[七个锁定发行包的补充核对](docs/delivery/locked-wheel-licenses.md)列明发行方声明与组件限制。

## Python 锁定依赖

| 包 | 锁定版本 | 范围 | 许可证声明 | 元数据依据 | 来源 |
|---|---|---|---|---|---|
| agentdescent | 0.4.6 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/agentdescent/0.4.6/) |
| aiofile | 3.12.3 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/aiofile/3.12.3/) |
| aiofiles | 25.1.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/aiofiles/25.1.0/) |
| aiohappyeyeballs | 2.7.1 | 传递或开发依赖 | PSF-2.0 | installed_metadata | [PyPI](https://pypi.org/project/aiohappyeyeballs/2.7.1/) |
| aiohttp | 3.14.5 | 传递或开发依赖 | Apache-2.0 AND MIT | installed_metadata | [PyPI](https://pypi.org/project/aiohttp/3.14.5/) |
| aiosignal | 1.4.0 | 传递或开发依赖 | Apache 2.0 | installed_metadata | [PyPI](https://pypi.org/project/aiosignal/1.4.0/) |
| aiosqlite | 0.22.1 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/aiosqlite/0.22.1/) |
| alembic | 1.20.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/alembic/1.20.1/) |
| annotated-doc | 0.0.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/annotated-doc/0.0.5/) |
| annotated-types | 0.8.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/annotated-types/0.8.0/) |
| anthropic | 2.1.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/anthropic/2.1.0/) |
| anyio | 4.14.2 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/anyio/4.14.2/) |
| asgiref | 3.13.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/asgiref/3.13.0/) |
| ast-serialize | 0.13.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/ast-serialize/0.13.1/) |
| attrs | 26.1.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/attrs/26.1.0/) |
| authlib | 1.9.1 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/authlib/1.9.1/) |
| babel | 2.18.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/babel/2.18.0/) |
| backports-tarfile | 1.2.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/backports-tarfile/1.2.0/) |
| beartype | 0.23.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/beartype/0.23.1/) |
| beautifulsoup4 | 4.15.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/beautifulsoup4/4.15.0/) |
| cacheout | 0.17.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/cacheout/0.17.0/) |
| cachetools | 7.2.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/cachetools/7.2.4/) |
| caio | 0.12.9 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/caio/0.12.9/) |
| certifi | 2026.10.19 | 传递或开发依赖 | MPL-2.0 | installed_metadata | [PyPI](https://pypi.org/project/certifi/2026.10.19/) |
| cffi | 2.1.1 | 传递或开发依赖 | MIT-0 | installed_metadata | [PyPI](https://pypi.org/project/cffi/2.1.1/) |
| charset-normalizer | 3.5.2 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/charset-normalizer/3.5.2/) |
| click | 8.5.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/click/8.5.0/) |
| colorama | 0.4.6 | 传递或开发依赖 | BSD License | locked_wheel_metadata | [PyPI](https://pypi.org/project/colorama/0.4.6/) |
| contourpy | 1.3.3 | 传递或开发依赖 | BSD 3-Clause License | installed_metadata | [PyPI](https://pypi.org/project/contourpy/1.3.3/) |
| courlan | 1.4.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/courlan/1.4.0/) |
| cryptography | 50.0.2 | 传递或开发依赖 | Apache-2.0 OR BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/cryptography/50.0.2/) |
| cycler | 0.12.1 | 传递或开发依赖 | Copyright (c) 2015, matplotlib project | installed_metadata | [PyPI](https://pypi.org/project/cycler/0.12.1/) |
| cyclopts | 5.2.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/cyclopts/5.2.0/) |
| dashscope | 2.0.1 | 传递或开发依赖 | Apache 2.0 | installed_metadata | [PyPI](https://pypi.org/project/dashscope/2.0.1/) |
| dateparser | 1.4.3 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/dateparser/1.4.3/) |
| detect-secrets | 1.5.0 | 传递或开发依赖 | Apache Software License | installed_metadata | [PyPI](https://pypi.org/project/detect-secrets/1.5.0/) |
| dnspython | 2.9.0 | 传递或开发依赖 | ISC | installed_metadata | [PyPI](https://pypi.org/project/dnspython/2.9.0/) |
| docstring-parser | 0.18.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/docstring-parser/0.18.0/) |
| docx2txt | 0.9 | 传递或开发依赖 | 发行包元数据未声明，待人工核对 | installed_metadata | [PyPI](https://pypi.org/project/docx2txt/0.9/) |
| email-validator | 2.3.0 | 传递或开发依赖 | Unlicense | installed_metadata | [PyPI](https://pypi.org/project/email-validator/2.3.0/) |
| et-xmlfile | 2.0.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/et-xmlfile/2.0.0/) |
| exceptiongroup | 1.3.1 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/exceptiongroup/1.3.1/) |
| faker | 40.43.0 | 直接运行依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/faker/40.43.0/) |
| fastapi | 0.159.1 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/fastapi/0.159.1/) |
| fastmcp | 3.4.11 | 直接运行依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/fastmcp/3.4.11/) |
| fastmcp-slim | 3.4.11 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/fastmcp-slim/3.4.11/) |
| filelock | 3.32.7 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/filelock/3.32.7/) |
| fonttools | 4.67.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/fonttools/4.67.0/) |
| frozenlist | 1.8.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/frozenlist/1.8.0/) |
| fsspec | 2026.9.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/fsspec/2026.9.0/) |
| gitcode-api | 1.3.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/gitcode-api/1.3.4/) |
| googleapis-common-protos | 1.75.5 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/googleapis-common-protos/1.75.5/) |
| greenlet | 3.5.6 | 传递或开发依赖 | MIT AND PSF-2.0 | installed_metadata | [PyPI](https://pypi.org/project/greenlet/3.5.6/) |
| griffelib | 2.4.1 | 传递或开发依赖 | ISC | installed_metadata | [PyPI](https://pypi.org/project/griffelib/2.4.1/) |
| grpcio | 1.84.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/grpcio/1.84.0/) |
| h11 | 0.16.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/h11/0.16.0/) |
| hf-xet | 1.7.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/hf-xet/1.7.0/) |
| htmldate | 1.11.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/htmldate/1.11.0/) |
| httpcore | 1.0.9 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/httpcore/1.0.9/) |
| httpcore2 | 2.16.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/httpcore2/2.16.0/) |
| httptools | 0.9.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/httptools/0.9.0/) |
| httpx | 0.28.1 | 直接运行依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/httpx/0.28.1/) |
| httpx-sse | 0.4.3 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/httpx-sse/0.4.3/) |
| httpx2 | 2.16.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/httpx2/2.16.0/) |
| huggingface-hub | 2.2.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/huggingface-hub/2.2.0/) |
| hypothesis | 6.170.5 | 传递或开发依赖 | MPL-2.0 | installed_metadata | [PyPI](https://pypi.org/project/hypothesis/6.170.5/) |
| idna | 3.20 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/idna/3.20/) |
| importlib-metadata | 9.0.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/importlib-metadata/9.0.1/) |
| iniconfig | 2.3.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/iniconfig/2.3.1/) |
| intelli-router | 0.1.0b1 | 传递或开发依赖 | 发行包元数据未声明，待人工核对 | installed_metadata | [PyPI](https://pypi.org/project/intelli-router/0.1.0b1/) |
| jaraco-classes | 3.4.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/jaraco-classes/3.4.0/) |
| jaraco-context | 6.1.2 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jaraco-context/6.1.2/) |
| jaraco-functools | 4.6.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jaraco-functools/4.6.0/) |
| jeepney | 0.9.0 | 传递或开发依赖 | MIT | locked_wheel_metadata | [PyPI](https://pypi.org/project/jeepney/0.9.0/) |
| jinja2 | 3.1.6 | 直接运行依赖 | BSD License | installed_metadata | [PyPI](https://pypi.org/project/jinja2/3.1.6/) |
| jiter | 0.17.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jiter/0.17.0/) |
| joserfc | 1.7.7 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/joserfc/1.7.7/) |
| json-repair | 0.64.1 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/json-repair/0.64.1/) |
| jsonref | 1.1.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jsonref/1.1.0/) |
| jsonschema | 4.26.0 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jsonschema/4.26.0/) |
| jsonschema-path | 0.5.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/jsonschema-path/0.5.0/) |
| jsonschema-specifications | 2025.9.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/jsonschema-specifications/2025.9.1/) |
| justext | 3.0.2 | 传递或开发依赖 | The BSD 2-Clause License | installed_metadata | [PyPI](https://pypi.org/project/justext/3.0.2/) |
| keyring | 25.7.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/keyring/25.7.0/) |
| kiwisolver | 1.5.1 | 传递或开发依赖 | ========================= | installed_metadata | [PyPI](https://pypi.org/project/kiwisolver/1.5.1/) |
| librt | 0.16.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/librt/0.16.0/) |
| loguru | 0.7.3 | 直接运行依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/loguru/0.7.3/) |
| lxml | 6.1.3 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/lxml/6.1.3/) |
| lxml-html-clean | 0.4.5 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/lxml-html-clean/0.4.5/) |
| mako | 1.4.3 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/mako/1.4.3/) |
| markdown-it-py | 4.2.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/markdown-it-py/4.2.0/) |
| markdownify | 1.2.4 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/markdownify/1.2.4/) |
| markupsafe | 3.0.4 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/markupsafe/3.0.4/) |
| matplotlib | 3.11.2 | 传递或开发依赖 | License agreement for matplotlib versions 1.3.0 and later | installed_metadata | [PyPI](https://pypi.org/project/matplotlib/3.11.2/) |
| mcp | 1.30.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/mcp/1.30.0/) |
| mdurl | 0.1.2 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/mdurl/0.1.2/) |
| mermaid-py | 0.8.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/mermaid-py/0.8.4/) |
| more-itertools | 11.2.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/more-itertools/11.2.1/) |
| multidict | 7.1.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/multidict/7.1.0/) |
| mypy | 2.4.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/mypy/2.4.0/) |
| mypy-extensions | 1.1.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/mypy-extensions/1.1.0/) |
| numpy | 2.4.6 | 传递或开发依赖 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | installed_metadata | [PyPI](https://pypi.org/project/numpy/2.4.6/) |
| oauthlib | 4.0.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/oauthlib/4.0.0/) |
| openai | 3.36.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/openai/3.36.1/) |
| openapi-pydantic | 0.6.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/openapi-pydantic/0.6.0/) |
| openjiuwen | 0.1.22 | 直接运行依赖 | 发行包元数据未声明，待人工核对 | installed_metadata | [PyPI](https://pypi.org/project/openjiuwen/0.1.22/) |
| openpyxl | 3.1.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/openpyxl/3.1.5/) |
| opentelemetry-api | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-api/1.45.1/) |
| opentelemetry-exporter-http-transport | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-http-transport/0.66b1/) |
| opentelemetry-exporter-otlp | 1.45.1 | 直接运行依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-otlp/1.45.1/) |
| opentelemetry-exporter-otlp-common | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-otlp-common/0.66b1/) |
| opentelemetry-exporter-otlp-proto-common | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-otlp-proto-common/1.45.1/) |
| opentelemetry-exporter-otlp-proto-grpc | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-otlp-proto-grpc/1.45.1/) |
| opentelemetry-exporter-otlp-proto-http | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-exporter-otlp-proto-http/1.45.1/) |
| opentelemetry-instrumentation | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation/0.66b1/) |
| opentelemetry-instrumentation-aiohttp-client | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-aiohttp-client/0.66b1/) |
| opentelemetry-instrumentation-asgi | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-asgi/0.66b1/) |
| opentelemetry-instrumentation-fastapi | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-fastapi/0.66b1/) |
| opentelemetry-instrumentation-httpx | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-httpx/0.66b1/) |
| opentelemetry-instrumentation-requests | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-requests/0.66b1/) |
| opentelemetry-proto | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-proto/1.45.1/) |
| opentelemetry-sdk | 1.45.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-sdk/1.45.1/) |
| opentelemetry-semantic-conventions | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-semantic-conventions/0.66b1/) |
| opentelemetry-util-http | 0.66b1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/opentelemetry-util-http/0.66b1/) |
| orjson | 3.13.0 | 传递或开发依赖 | MPL-2.0 AND (Apache-2.0 OR MIT) | installed_metadata | [PyPI](https://pypi.org/project/orjson/3.13.0/) |
| packaging | 26.3 | 传递或开发依赖 | Apache-2.0 OR BSD-2-Clause | installed_metadata | [PyPI](https://pypi.org/project/packaging/26.3/) |
| pandas | 3.1.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/pandas/3.1.0/) |
| pathable | 0.6.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/pathable/0.6.0/) |
| pathspec | 1.1.1 | 传递或开发依赖 | Mozilla Public License 2.0 (MPL 2.0) | installed_metadata | [PyPI](https://pypi.org/project/pathspec/1.1.1/) |
| pdfminer-six | 20260107 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pdfminer-six/20260107/) |
| pdfplumber | 0.11.10 | 直接运行依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/pdfplumber/0.11.10/) |
| pillow | 13.0.0 | 直接运行依赖 | MIT-CMU | installed_metadata | [PyPI](https://pypi.org/project/pillow/13.0.0/) |
| platformdirs | 4.13.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/platformdirs/4.13.5/) |
| pluggy | 1.7.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pluggy/1.7.0/) |
| portalocker | 4.4.1 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/portalocker/4.4.1/) |
| propcache | 0.5.4 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/propcache/0.5.4/) |
| protobuf | 7.36.2 | 传递或开发依赖 | 3-Clause BSD License | installed_metadata | [PyPI](https://pypi.org/project/protobuf/7.36.2/) |
| py-key-value-aio | 0.4.6 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/py-key-value-aio/0.4.6/) |
| pycparser | 3.12 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/pycparser/3.12/) |
| pycryptodome | 4.1.0 | 传递或开发依赖 | BSD-2-Clause AND Unlicense AND MIT | installed_metadata | [PyPI](https://pypi.org/project/pycryptodome/4.1.0/) |
| pydantic | 2.14.1 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pydantic/2.14.1/) |
| pydantic-core | 2.50.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pydantic-core/2.50.1/) |
| pydantic-settings | 2.16.1 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pydantic-settings/2.16.1/) |
| pygments | 2.21.0 | 传递或开发依赖 | BSD-2-Clause | installed_metadata | [PyPI](https://pypi.org/project/pygments/2.21.0/) |
| pyjwt | 2.15.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pyjwt/2.15.1/) |
| pymilvus | 2.6.9 | 传递或开发依赖 | Apache Software License | installed_metadata | [PyPI](https://pypi.org/project/pymilvus/2.6.9/) |
| pyoxigraph | 0.5.12 | 传递或开发依赖 | MIT OR Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/pyoxigraph/0.5.12/) |
| pyparsing | 3.3.3 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pyparsing/3.3.3/) |
| pypdf | 6.21.4 | 直接运行依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/pypdf/6.21.4/) |
| pypdfium2 | 5.14.0 | 直接运行依赖 | BSD-3-Clause, Apache-2.0, dependency licenses | installed_metadata | [PyPI](https://pypi.org/project/pypdfium2/5.14.0/) |
| pyperclip | 1.11.0 | 传递或开发依赖 | BSD | installed_metadata | [PyPI](https://pypi.org/project/pyperclip/1.11.0/) |
| pysbd | 0.3.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pysbd/0.3.4/) |
| pytest | 9.1.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pytest/9.1.1/) |
| pytest-asyncio | 1.4.0 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/pytest-asyncio/1.4.0/) |
| python-dateutil | 3.0.0 | 传递或开发依赖 | Dual License | installed_metadata | [PyPI](https://pypi.org/project/python-dateutil/3.0.0/) |
| python-docx | 1.2.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/python-docx/1.2.0/) |
| python-dotenv | 1.2.4 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/python-dotenv/1.2.4/) |
| python-multipart | 0.0.32 | 直接运行依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/python-multipart/0.0.32/) |
| python-pptx | 1.0.2 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/python-pptx/1.0.2/) |
| pytz | 2026.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pytz/2026.5/) |
| pywin32 | 312 | 传递或开发依赖 | PSF，所附组件另有许可 | locked_wheel_metadata | [PyPI](https://pypi.org/project/pywin32/312/) |
| pywin32-ctypes | 0.2.3 | 传递或开发依赖 | BSD-3-Clause | locked_wheel_metadata | [PyPI](https://pypi.org/project/pywin32-ctypes/0.2.3/) |
| pyxlsb | 1.0.10 | 传递或开发依赖 | LGPLv3+ | installed_metadata | [PyPI](https://pypi.org/project/pyxlsb/1.0.10/) |
| pyyaml | 6.0.3 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/pyyaml/6.0.3/) |
| referencing | 0.37.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/referencing/0.37.0/) |
| regex | 2026.9.29 | 传递或开发依赖 | Apache-2.0 AND CNRI-Python | installed_metadata | [PyPI](https://pypi.org/project/regex/2026.9.29/) |
| reportlab | 5.1.0 | 直接运行依赖 | BSD license (see license.txt for details), Copyright (c) 2000-2025, ReportLab Inc. | installed_metadata | [PyPI](https://pypi.org/project/reportlab/5.1.0/) |
| requests | 2.34.2 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/requests/2.34.2/) |
| rich | 15.0.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/rich/15.0.0/) |
| rich-rst | 2.2.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/rich-rst/2.2.0/) |
| rpds-py | 2026.9.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/rpds-py/2026.9.1/) |
| ruff | 0.17.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/ruff/0.17.1/) |
| safetensors | 0.8.0 | 传递或开发依赖 | Apache Software License | installed_metadata | [PyPI](https://pypi.org/project/safetensors/0.8.0/) |
| secretstorage | 3.5.0 | 传递或开发依赖 | BSD-3-Clause | locked_wheel_metadata | [PyPI](https://pypi.org/project/secretstorage/3.5.0/) |
| setuptools | 84.2.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/setuptools/84.2.1/) |
| shellingham | 1.5.4 | 传递或开发依赖 | ISC License | installed_metadata | [PyPI](https://pypi.org/project/shellingham/1.5.4/) |
| six | 1.17.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/six/1.17.0/) |
| sniffio | 1.3.1 | 传递或开发依赖 | MIT OR Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/sniffio/1.3.1/) |
| sortedcontainers | 2.4.0 | 传递或开发依赖 | Apache 2.0 | installed_metadata | [PyPI](https://pypi.org/project/sortedcontainers/2.4.0/) |
| soupsieve | 2.10 | 传递或开发依赖 | MIT | locked_wheel_metadata | [PyPI](https://pypi.org/project/soupsieve/2.10/) |
| soupsieve | 3.0.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/soupsieve/3.0.4/) |
| sqlalchemy | 2.1.6 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/sqlalchemy/2.1.6/) |
| sqlmodel | 0.0.48 | 直接运行依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/sqlmodel/0.0.48/) |
| sse-starlette | 3.5.0 | 直接运行依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/sse-starlette/3.5.0/) |
| starlette | 1.9.0 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/starlette/1.9.0/) |
| tenacity | 9.2.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/tenacity/9.2.1/) |
| tiktoken | 0.14.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/tiktoken/0.14.0/) |
| tld | 0.13.2 | 传递或开发依赖 | MPL-1.1 OR GPL-2.0-only OR LGPL-2.1-or-later | installed_metadata | [PyPI](https://pypi.org/project/tld/0.13.2/) |
| tokenizers | 0.23.3 | 传递或开发依赖 | Apache Software License | installed_metadata | [PyPI](https://pypi.org/project/tokenizers/0.23.3/) |
| tqdm | 4.70.1 | 传递或开发依赖 | MPL-2.0 AND MIT | installed_metadata | [PyPI](https://pypi.org/project/tqdm/4.70.1/) |
| trafilatura | 2.3.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/trafilatura/2.3.1/) |
| transformers | 5.20.2 | 传递或开发依赖 | Apache 2.0 License | installed_metadata | [PyPI](https://pypi.org/project/transformers/5.20.2/) |
| truststore | 0.10.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/truststore/0.10.5/) |
| typer | 0.27.3 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/typer/0.27.3/) |
| typing-extensions | 4.16.0 | 传递或开发依赖 | PSF-2.0 | installed_metadata | [PyPI](https://pypi.org/project/typing-extensions/4.16.0/) |
| typing-inspection | 0.4.4 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/typing-inspection/0.4.4/) |
| tzdata | 2026.5 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/tzdata/2026.5/) |
| tzlocal | 5.4.5 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/tzlocal/5.4.5/) |
| uncalled-for | 0.4.1 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/uncalled-for/0.4.1/) |
| urllib3 | 2.8.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/urllib3/2.8.0/) |
| uvicorn | 0.54.0 | 直接运行依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/uvicorn/0.54.0/) |
| uvloop | 0.23.0 | 传递或开发依赖 | MIT License | installed_metadata | [PyPI](https://pypi.org/project/uvloop/0.23.0/) |
| watchfiles | 1.3.0 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/watchfiles/1.3.0/) |
| websocket-client | 1.9.2 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/websocket-client/1.9.2/) |
| websockets | 17.3 | 传递或开发依赖 | BSD-3-Clause | installed_metadata | [PyPI](https://pypi.org/project/websockets/17.3/) |
| win32-setctime | 1.2.0 | 传递或开发依赖 | MIT | locked_wheel_metadata | [PyPI](https://pypi.org/project/win32-setctime/1.2.0/) |
| wrapt | 2.5.2 | 传递或开发依赖 | BSD-2-Clause | installed_metadata | [PyPI](https://pypi.org/project/wrapt/2.5.2/) |
| xlrd | 2.0.2 | 传递或开发依赖 | BSD | installed_metadata | [PyPI](https://pypi.org/project/xlrd/2.0.2/) |
| xlsxwriter | 3.3.5 | 传递或开发依赖 | BSD-2-Clause | installed_metadata | [PyPI](https://pypi.org/project/xlsxwriter/3.3.5/) |
| yarl | 1.25.1 | 传递或开发依赖 | Apache-2.0 | installed_metadata | [PyPI](https://pypi.org/project/yarl/1.25.1/) |
| zipp | 4.1.2 | 传递或开发依赖 | MIT | installed_metadata | [PyPI](https://pypi.org/project/zipp/4.1.2/) |

## 复赛中文 Web 工作台的直接依赖（含构建与测试）

React/TypeScript 前端位于 web/src/final/，由 Vite 构建，与 FastAPI 组成复赛主入口。
下表包含 web/package.json 的运行与开发直接依赖；完整传递依赖见 web/package-lock.json。
同一前端工程仍保留旧版兼容页面。

| 包 | 锁定版本 | 许可证声明 | 来源 |
|---|---|---|---|
| @playwright/test | 1.62.1 | Apache-2.0 | [npm](https://www.npmjs.com/package/@playwright/test) |
| @tailwindcss/vite | 4.3.3 | MIT | [npm](https://www.npmjs.com/package/@tailwindcss/vite) |
| @tanstack/react-query | 5.104.5 | MIT | [npm](https://www.npmjs.com/package/@tanstack/react-query) |
| @types/react | 18.3.31 | MIT | [npm](https://www.npmjs.com/package/@types/react) |
| @types/react-dom | 18.3.7 | MIT | [npm](https://www.npmjs.com/package/@types/react-dom) |
| @vitejs/plugin-react | 5.2.0 | MIT | [npm](https://www.npmjs.com/package/@vitejs/plugin-react) |
| lucide-react | 0.468.0 | ISC | [npm](https://www.npmjs.com/package/lucide-react) |
| openapi-typescript | 7.13.0 | MIT | [npm](https://www.npmjs.com/package/openapi-typescript) |
| pdfjs-dist | 4.10.38 | Apache-2.0 | [npm](https://www.npmjs.com/package/pdfjs-dist) |
| prettier | 3.9.10 | MIT | [npm](https://www.npmjs.com/package/prettier) |
| react | 18.3.1 | MIT | [npm](https://www.npmjs.com/package/react) |
| react-dom | 18.3.1 | MIT | [npm](https://www.npmjs.com/package/react-dom) |
| react-router-dom | 7.18.5 | MIT | [npm](https://www.npmjs.com/package/react-router-dom) |
| tailwindcss | 4.3.3 | MIT | [npm](https://www.npmjs.com/package/tailwindcss) |
| typescript | 5.9.3 | Apache-2.0 | [npm](https://www.npmjs.com/package/typescript) |
| vite | 7.3.7 | MIT | [npm](https://www.npmjs.com/package/vite) |
| zustand | 4.5.7 | MIT | [npm](https://www.npmjs.com/package/zustand) |

## 作用与额外素材

openJiuwen（sqlite extra）承载 Harness、六角色协作、确认与备选 SwarmFlow；
aiosqlite 支撑 SDK 的异步 SQLite 存储；FastMCP 提供角色工具协议，FastAPI 提供 Web API；
SQLModel 保存业务审计状态。
pdfplumber/PDFium 读取和渲染单据；ReportLab/Pillow 生成合成样例；Pydantic 校验数据契约。
React/ReactDOM、React Query、React Router 和 Lucide 支撑复赛中文 Web 工作台。
TypeScript/Vite/TailwindCSS 用于类型检查、构建和样式；Playwright 用于浏览器验收。
PDF.js、Zustand 保留用于旧版兼容页面。Python 开发包用于静态检查、测试和密钥检测。

Tesseract 为可选系统 OCR 运行时。中文模型来源为 tesseract-ocr/tessdata_fast，
已记录 revision `87416418657359cb625c412a48b6e1d6d41c29bd`，Apache-2.0；
chi_sim.traineddata SHA256 `a5fcb6f0db1e1d6d8522f39db4e848f05984669172e584e8d76b6b3141e1f730`。
下载目录和安装说明见 src/loanreview/extraction/README.md；本脚本不下载运行时、模型或其他素材。
