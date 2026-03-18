from abc import ABC, abstractmethod
from typing import Iterable, Dict

class PaperStore(ABC):
    @abstractmethod
    def save(self, papers: Iterable[Dict]) -> None:
        ...
