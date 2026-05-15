"""Legal vertical Pydantic schemas.

Most callers import from this package instead of the concrete `schemas` module
so future schema splits do not force another repo-wide import churn.
"""

from .schemas import *  # noqa: F403
