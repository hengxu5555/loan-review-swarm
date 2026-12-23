"""Agent import bounds; all decoder/image limits retain the hardened baseline."""

from dataclasses import replace

from loanreview.parsing.limits import DEFAULT_LIMITS

AGENT_LIMITS = replace(
    DEFAULT_LIMITS, max_documents=60, max_file_bytes=50 * 1024 * 1024, max_case_bytes=200 * 1024 * 1024
)
