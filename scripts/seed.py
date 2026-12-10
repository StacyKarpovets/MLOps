from __future__ import annotations

import sys

from nimbusdesk.db import init_db
from nimbusdesk.rag import index_corpus


def main() -> int:
    init_db()
    stats = index_corpus(verbose=True)
    print(
        "seed complete: documents=%s chunks=%s (idempotent; existing tickets untouched)"
        % (stats["documents"], stats["chunks"])
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
