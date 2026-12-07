"""Project knowledge bases."""
from .index import KnowledgeBase
from .registry import register, resolve

__all__ = ["KnowledgeBase", "register", "resolve"]
