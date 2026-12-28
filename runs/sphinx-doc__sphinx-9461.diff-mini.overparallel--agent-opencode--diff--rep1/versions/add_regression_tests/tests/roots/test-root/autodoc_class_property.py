"""Test module for classmethod-wrapped properties."""

from abc import abstractmethod


class BaseClass:
    """Base class with class properties."""

    @classmethod
    @property
    def baseclass_class_property(cls):
        """Documented base class property."""
        return 'baseclass_class_property'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """Documented abstract base class property."""
        return 'baseclass_abstract_class_property'


class SubClass(BaseClass):
    """Subclass exercising inherited and overridden class properties."""

    @classmethod
    @property
    def baseclass_class_property(cls):
        """Overridden base class property."""
        return 'overridden_baseclass_class_property'

    @classmethod
    @property
    def subclass_class_property(cls):
        """Documented subclass class property."""
        return 'subclass_class_property'
