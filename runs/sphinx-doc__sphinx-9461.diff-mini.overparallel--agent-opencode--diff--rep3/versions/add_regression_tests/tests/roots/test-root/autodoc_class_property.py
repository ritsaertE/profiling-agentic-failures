from abc import abstractmethod


class BaseClass:
    @classmethod
    @property
    def baseclass_class_property(cls):
        """A class property."""
        return 'baseclass_class_property'

    @classmethod
    @property
    @abstractmethod
    def baseclass_abstract_class_property(cls):
        """An abstract class property."""
        return 'baseclass_abstract_class_property'

    @classmethod
    @property
    def baseclass_inherited_class_property(cls):
        """An inherited class property."""
        return 'baseclass_inherited_class_property'

    @classmethod
    @property
    def baseclass_overridden_class_property(cls):
        """An overridden class property."""
        return 'baseclass_overridden_class_property'


class SubClass(BaseClass):
    @classmethod
    @property
    def subclass_class_property(cls):
        """A subclass class property."""
        return 'subclass_class_property'

    @classmethod
    @property
    def baseclass_overridden_class_property(cls):
        """Subclass override of a class property."""
        return 'overridden_class_property'
