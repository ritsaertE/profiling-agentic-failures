from abc import ABC, abstractmethod


class BaseClass(ABC):
    """Base class with class properties."""

    @classmethod
    @property
    def baseclass_class_property(cls):
        """A documented class property."""
        return 'baseclass property'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """An abstract class property."""
        return 'baseclass abstract property'


class SubClass(BaseClass):
    """Subclass with inherited and overridden class properties."""

    @classmethod
    @property
    def subclass_class_property(cls):
        """A subclass class property."""
        return 'subclass property'

    @classmethod
    @property
    def baseclass_abstract_class_property(cls):
        """An overridden abstract class property."""
        return 'subclass abstract property'
