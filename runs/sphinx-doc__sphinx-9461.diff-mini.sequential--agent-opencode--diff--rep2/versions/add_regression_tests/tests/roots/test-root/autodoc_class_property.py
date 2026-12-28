from abc import abstractmethod


class BaseClass:
    @classmethod
    @property
    def baseclass_class_property(cls):
        """Some class property."""
        return 'property'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """Some abstract class property."""
        return 'abstract property'


class SubClass(BaseClass):
    @classmethod
    @property
    def subclass_class_property(cls):
        """Some subclass class property."""
        return 'subclass property'

    @classmethod
    @property
    @abstractmethod
    def subclass_abstract_class_property(cls):
        """Some subclass abstract class property."""
        return 'subclass abstract property'

    @classmethod
    @property
    def baseclass_class_property(cls):
        """Overridden class property."""
        return 'overridden property'
