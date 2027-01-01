"""Authenticate v4 records in memory. No key creation, file access or legacy fallback."""

import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol

from platforms.base import DirectoryId
from .history import check_size, plan_bytes
from .history_v4 import Entry, UnverifiedPlan, decode, validated_fields


class KeyReader(Protocol):
    def read(self) -> bytes: ...


class AuthenticationError(ValueError):
    """Stop the batch. Do not try a different format, key or earlier record."""


@dataclass(frozen=True, slots=True)
class AuthenticatedPlan:
    """Authenticated record only. The caller still has to check actual files."""

    batch: str
    platform: str
    root: DirectoryId
    files: tuple[Entry, ...]
    filename: str
    raw_digest: bytes


def _read_key(store):
    key = store.read()  # Propagate missing/locked credentials. Never initialize on read.
    if type(key) is not bytes or len(key) != 32:
        raise AuthenticationError("本机 v4 密钥格式异常，已停止操作。")
    return key


def _tag(plan: UnverifiedPlan, store: KeyReader) -> str:
    files = [(entry.original, entry.destination, entry.identity) for entry in plan.files]
    payload = plan_bytes([4, plan.batch, plan.platform, plan.root, files])
    return hmac.digest(_read_key(store), b"FileSorter/v4\0" + payload, "sha256").hex()


def prefix_receipt(plan: AuthenticatedPlan, count: int, store: KeyReader) -> bytes:
    """Two-byte big-endian prefix length followed by a domain-separated tag."""
    if type(count) is not int or not 0 < count < len(plan.files):
        raise AuthenticationError("中断记录的完成数量无效。")
    length = count.to_bytes(2, "big")
    payload = b"FileSorter/v4/prefix\0" + plan.batch.encode("ascii") + plan.raw_digest + length
    return length + hmac.digest(_read_key(store), payload, "sha256")


def verify_prefix(raw: bytes, plan: AuthenticatedPlan, store: KeyReader) -> int:
    count = int.from_bytes(raw[:2], "big")
    if len(raw) != 34 or not hmac.compare_digest(raw, prefix_receipt(plan, count, store)):
        raise AuthenticationError("中断记录认证失败，请保留完整计划并核查文件位置。")
    return count


def sign_new(*, batch: str, platform: str, root: DirectoryId,
             files: tuple[Entry, ...], store: KeyReader) -> bytes:
    """Sign a newly prepared batch using an already initialized store."""
    # Validate all fields and the final byte budget before consulting the key store.
    draft = UnverifiedPlan(batch, platform, root, files, "0" * 64)
    fields = validated_fields(draft)
    check_size(len(plan_bytes(fields)))
    fields["mac"] = _tag(draft, store)
    return plan_bytes(fields)


def verify(raw: bytes, *, filename: str, platform: str, root: DirectoryId,
           store: KeyReader) -> AuthenticatedPlan:
    """Context must come from the active adapter, directory and record filename."""
    plan = decode(raw)
    if filename not in (f"{plan.batch}.v4.pending", f"{plan.batch}.v4.restoring",
                        f"{plan.batch}.v4.json"):
        raise AuthenticationError("v4 记录文件名、批次或状态不匹配。")
    if platform != plan.platform:
        raise AuthenticationError("此记录属于其他平台，已停止操作。")
    if (not isinstance(root, tuple) or any(type(n) is not int for n in root)
            or root != plan.root):
        raise AuthenticationError("整理目录身份不匹配，已停止操作。")
    if not hmac.compare_digest(_tag(plan, store), plan.mac):
        raise AuthenticationError("v4 记录认证失败，请保留原记录并核对本机密钥和备份。")
    return AuthenticatedPlan(plan.batch, plan.platform, plan.root, plan.files, filename,
                             hashlib.sha256(raw).digest())


def recheck(raw: bytes, preview: AuthenticatedPlan, *, filename: str, platform: str,
            root: DirectoryId, store: KeyReader) -> AuthenticatedPlan:
    """Reauthenticate fresh bytes under the caller's directory lock."""
    current = verify(raw, filename=filename, platform=platform, root=root, store=store)
    if not isinstance(preview, AuthenticatedPlan) or current != preview:
        raise AuthenticationError("预览后记录发生变化，请重新预览。")
    return current
