"""租约交接领域的业务异常。"""
from __future__ import annotations


class HandoverError(Exception):
    """所有违反租约/受理规则的操作都抛这个异常，由调用方转成 ok=False。"""
