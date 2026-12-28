from abc import ABC, abstractmethod


class BaseClass(ABC):
    @classmethod
    @property
    def baseclass_class_property(cls):
        """Some class property."""
        return "property"

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """Some abstract class property."""


class SubClass(BaseClass):
    @classmethod
    @property
    def subclass_class_property(cls):
        """Some subclass class property."""
        return "property"

    @classmethod
    @property
    @abstractmethod
    def subclass_abstract_class_property(cls):
        """Some abstract subclass class property."""

    @classmethod
    @property
    def baseclass_class_property(cls):
        """Some overridden class property."""
        return "overridden property"
