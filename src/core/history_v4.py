"""Pure v4 wire format. Name checks do not authenticate data or verify disk state."""

import json
import re
from dataclasses import dataclass

from platforms.base import DirectoryId, FileIdentity
from .history import check_size, plan_bytes, unique_fields
from .integrity import validate_identity
from .organizer import check_count
from .paths_v4 import validate_paths


@dataclass(frozen=True, slots=True)
class Entry:
    original: tuple[str]
    destination: tuple[str, str]
    identity: FileIdentity


@dataclass(frozen=True, slots=True)
class UnverifiedPlan:
    batch: str
    platform: str
    root: DirectoryId
    files: tuple[Entry, ...]
    mac: str


def _parts(value, count):
    if not isinstance(value, list) or len(value) != count:
        raise ValueError("v4 路径段数量无效。")
    for part in value:
        if not isinstance(part, str) or not part:
            raise ValueError("v4 路径段必须是非空字符串。")
        part.encode("utf-8")  # Reject lone surrogates introduced by JSON escapes.
    return tuple(value)


def _validate(data):
    fields = {"version", "batch", "platform", "root", "files", "mac"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError("v4 记录字段缺失或多余。")
    if type(data["version"]) is not int or data["version"] != 4:
        raise ValueError("需要整数版本号 4。")
    batch, platform, root, files, mac = (data[k] for k in ("batch", "platform", "root", "files", "mac"))
    if not isinstance(batch, str) or not re.fullmatch(r"batch-[0-9]{20}", batch):
        raise ValueError("v4 批次编号无效。")
    if platform not in ("windows", "macos"):
        raise ValueError("v4 平台标识无效。")
    if (not isinstance(root, list) or len(root) != 2
            or any(type(n) is not int for n in root)
            or not 0 <= root[0] < 2**64 or not 0 < root[1] < 2**128):
        raise ValueError("v4 根目录标识无效。")
    if not isinstance(mac, str) or not re.fullmatch(r"[0-9a-f]{64}", mac):
        raise ValueError("v4 认证码格式无效。")
    if not isinstance(files, list):
        raise ValueError("v4 文件清单必须是数组。")
    check_count(len(files))
    entries = []
    seen = set()
    for row in files:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("v4 文件条目结构无效。")
        original, destination, identity = row
        validate_identity(identity)
        key = tuple(identity[:2])
        if key[0] != root[0] or not key[1] or key == tuple(root) or key in seen:
            raise ValueError("v4 文件标识无效、重复或跨卷。")
        seen.add(key)
        entries.append(Entry(_parts(original, 1), _parts(destination, 2), FileIdentity(*identity)))
    validate_paths(platform, entries)
    return UnverifiedPlan(batch, platform, tuple(root), tuple(entries), mac)


def _reject_number(token):
    raise ValueError("v4 仅允许整数。")


def decode(raw: bytes) -> UnverifiedPlan:
    """Validate bounded JSON without consulting the filesystem or trusting its names."""
    if not isinstance(raw, bytes):
        raise ValueError("v4 记录必须为 UTF-8 字节。")
    check_size(len(raw))
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields,
                          parse_float=_reject_number, parse_constant=_reject_number)
    except (ValueError, RecursionError) as exc:
        raise ValueError("v4 记录编码或 JSON 格式异常。") from exc
    return _validate(data)


def validated_fields(plan: UnverifiedPlan) -> dict:
    """Return a fresh wire mapping, including a fixed-width MAC field."""
    if not isinstance(plan, UnverifiedPlan) or not isinstance(plan.files, tuple):
        raise ValueError("v4 记录对象无效。")
    check_count(len(plan.files))
    if not isinstance(plan.root, tuple):
        raise ValueError("v4 根目录标识无效。")
    files = []
    for entry in plan.files:
        if (not isinstance(entry, Entry) or not isinstance(entry.original, tuple)
                or not isinstance(entry.destination, tuple) or not isinstance(entry.identity, FileIdentity)):
            raise ValueError("v4 文件条目对象无效。")
        files.append([list(entry.original), list(entry.destination), list(entry.identity)])
    data = dict(version=4, batch=plan.batch, platform=plan.platform, root=list(plan.root),
                files=files, mac=plan.mac)
    _validate(data)
    return data


def encode(plan: UnverifiedPlan) -> bytes:
    """Serialize a structurally valid plan. This does not generate or verify a MAC."""
    raw = plan_bytes(validated_fields(plan))
    check_size(len(raw))
    return raw
