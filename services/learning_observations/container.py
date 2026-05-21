"""Learning-observation wiring owned by the learning bounded area."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from container import Container
    from repositories.learning_observations import LearningObservationRepository
    from services.learning_observations import LearningObservationService


class LearningObservationContainer:
    """Lazy dependencies for post-turn learning observations."""

    def __init__(self, root: "Container"):
        self._root = root
        self._repo = None
        self._service = None

    @property
    def learning_observation_repo(self) -> "LearningObservationRepository":
        if self._repo is None:
            from repositories.learning_observations import LearningObservationRepository

            self._repo = LearningObservationRepository(self._root.mongodb)
        return self._repo

    @property
    def learning_observation_service(self) -> "LearningObservationService":
        if self._service is None:
            from services.learning_observations import LearningObservationService

            self._service = LearningObservationService(self.learning_observation_repo)
        return self._service
