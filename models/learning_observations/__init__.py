"""Learning-observation models.

These models describe observe-only candidates emitted by Context Engine after
an AI turn. They are not Knowledge Base entries and must not be auto-applied
to future prompts without a separate governance workflow.
"""

from models.learning_observations.schemas import (
    LearningObservationCandidate,
    LearningObservationIngestRequest,
)

__all__ = [
    "LearningObservationCandidate",
    "LearningObservationIngestRequest",
]
