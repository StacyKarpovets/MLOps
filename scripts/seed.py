from __future__ import annotations

import sys

from nimbusdesk.config import load_config
from nimbusdesk.db import init_db
from nimbusdesk.memory import rebuild_index
from nimbusdesk.rag import index_corpus


def main() -> int:
    init_db()
    stats = index_corpus(verbose=True)
    memory_count = rebuild_index(load_config())
    print(
        "seed complete: documents=%s chunks=%s memory_facts=%s "
        "(idempotent; existing tickets untouched)"
        % (stats["documents"], stats["chunks"], memory_count)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
