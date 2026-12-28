from abc import ABC, abstractmethod


class BaseClass(ABC):
    @classmethod
    @property
    def baseclass_class_property(cls):
        """Some class property."""
        return 'baseclass'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """Some abstract class property."""
        return 'baseclass-abstract'


class SubClass(BaseClass):
    @classmethod
    @property
    def subclass_class_property(cls):
        """Some subclass class property."""
        return 'subclass'

    @classmethod
    @property
    def baseclass_abstract_class_property(cls):
        """Overridden abstract class property."""
        return 'subclass-abstract'
