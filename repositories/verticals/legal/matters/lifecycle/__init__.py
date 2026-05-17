"""Legal matter lifecycle persistence.

`LegalMatterRepository` is the stable public import. Its implementation is
split into small lifecycle, document-link, plan-capacity, tombstone, and
serialization modules so future agents can change one persistence concern
without scanning the entire matter repository.
"""

from repositories.verticals.legal.matters.lifecycle.matter_repository import (
    LegalMatterRepository,
)

__all__ = ["LegalMatterRepository"]
