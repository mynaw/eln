# -*- coding: utf-8 -*-
"""写接口门面：路由按资源拆分到 write_*.py，共用 write_common.router。

设计约束
  * 所有写操作过 store.Store，语义与 22_ELN 桌面端一致。
  * 已定稿（locked）的记录一律 423，和旧版一样，解锁后才能改。
  * 附件仍按「集合/反应/文件」三级目录落盘，由 store.import_attachment 负责。
"""
ATTACH_LIMIT_BYTES = 64 * 1024 * 1024
ATTACH_HARD_LIMIT_BYTES = 512 * 1024 * 1024

from .write_common import (  # noqa: F401
    Owner, _UPLOAD_AUTH_MAX,
    _UPLOAD_AUTH_TTL, _UPLOAD_AUTHS, _UPLOAD_LOCK, _content_json,
    _normalize_tags, router,
)
from .write_attachments import (  # noqa: F401
    upload_token_live, _prune_upload_auths, _claim_upload_auth,
    _finish_upload_auth, _check_owner, _guess_kind,
    _import_streamed_attachment,
)
from . import (  # noqa: F401
    collection_lock,
    write_collections,
    write_samples,
    write_reactions,
    write_components,
    write_attachments,
    write_blocks,
)
