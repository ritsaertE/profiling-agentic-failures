"""Classes with classmethod-wrapped properties."""

from abc import ABC, abstractmethod


class Base(ABC):
    """Base class with class properties."""

    @classmethod
    @property
    def class_property(cls):
        """Base class property."""
        return 'base'

    @classmethod
    @property
    @abstractmethod
    def abstract_class_property(cls):
        """Abstract class property."""
        return 'abstract'

    @classmethod
    @property
    def inherited_class_property(cls):
        """Inherited class property."""
        return 'inherited'


class Subclass(Base):
    """Subclass that overrides a class property."""

    @classmethod
    @property
    def class_property(cls):
        """Subclass class property."""
        return 'subclass'

    @classmethod
    @property
    def abstract_class_property(cls):
        """Concrete subclass class property."""
        return 'concrete'
