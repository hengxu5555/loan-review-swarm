"""Explicitly configured model transport; never enabled merely by importing it."""

from .structured import ModelUnavailable, StructuredClient, call_structured

__all__ = ["ModelUnavailable", "StructuredClient", "call_structured"]
