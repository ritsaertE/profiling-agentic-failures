"""Module for testing classmethod-wrapped properties."""

from abc import ABC, abstractmethod


class BaseClass(ABC):
    """Base class with class properties."""

    @classmethod
    @property
    def baseclass_class_property(cls):
        """Base class property."""
        return 'baseclass_class_property'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """Base class abstract property."""
        return 'baseclass_abstract_class_property'


class SubClass(BaseClass):
    """Subclass with inherited and overridden class properties."""

    @classmethod
    @property
    def subclass_class_property(cls):
        """Subclass property."""
        return 'subclass_class_property'

    @classmethod
    @property
    def baseclass_abstract_class_property(cls):
        """Overridden abstract property."""
        return 'overridden_abstract_property'
