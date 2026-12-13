"""
Categorical support for Matplotlib.

This module defines a class `UnitData` that provides an interface to
map categorical data to numerical data, and classes
`StrCategoryConverter`, `StrCategoryLocator`, and `StrCategoryFormatter`
that provide the machinery to use categorical data in Matplotlib.
"""

from collections import OrderedDict
from collections.abc import Mapping

import numpy as np

from matplotlib import _api, units
from matplotlib.ticker import Formatter, Locator


class StrCategoryConverter(units.ConversionInterface):
    @staticmethod
    def convert(value, unit, axis):
        """
        Convert strings in *value* to floats using mapping information stored
        in the *unit* object.

        Parameters
        ----------
        value : str or iterable
            Value or list of values to be converted.
        unit : `.UnitData`
            An object mapping strings to integers.
        axis : `~matplotlib.axis.Axis`
            The axis on which the converted value is plotted.

            .. versionadded:: 3.1
        """
        if unit is None:
            raise ValueError(
                'Missing category information for StrCategoryConverter; '
                'this might be caused by unintendedly mixing categorical and '
                'numeric data')
        # dtype = object preserves numerical pass throughs
        values = np.atleast_1d(np.array(value, dtype=object))
        # Empty data is valid categorical input and should not be treated as
        # numeric data (which would emit a deprecation warning).
        if values.size == 0:
            return []
        # pass through sequence of non binary numbers
        is_numlike = all(units.ConversionInterface.is_numlike(v)
                         and not isinstance(v, (str, bytes))
                         for v in values)
        if is_numlike:
            _api.warn_deprecated(
                "3.5", message="Support for passing numbers through unit "
                "converters is deprecated since %(since)s and support will be "
                "removed %(removal)s; use Axis.convert_units instead.")
            return np.asarray(value, dtype=float)
        if not all(isinstance(v, (str, bytes)) for v in values):
            raise TypeError("Categorical data must be strings or bytes")
        unit.update(values)
        mapping = unit._mapping
        return np.asarray([mapping[val] for val in values])

    @staticmethod
    def axisinfo(unit, axis):
        """
        Return the `.AxisInfo` for the category axis.

        Parameters
        ----------
        unit : `.UnitData`
            An object mapping strings to integers.
        axis : `~matplotlib.axis.Axis`
            The axis on which the converted value is plotted.
        """
        if unit is None:
            return None
        majloc = StrCategoryLocator(unit._mapping)
        majfmt = StrCategoryFormatter(unit._mapping)
        return units.AxisInfo(majloc=majloc, majfmt=majfmt)

    @staticmethod
    def default_units(data, axis):
        """
        Set and update the `.Axis` unit.

        Parameters
        ----------
        data : iterable of str
            Categorical data.
        axis : `~matplotlib.axis.Axis`
            The axis on which the converted value is plotted.
        """
        # the conversion call stack is default_units -> axis_info -> convert
        if axis.units is None:
            axis.set_units(UnitData(data))
        else:
            axis.units.update(data)
        return axis.units


class UnitData(Mapping):
    """
    Data class for mapping labels to integers.
    """

    def __init__(self, data=None):
        self._mapping = OrderedDict()
        if data is not None:
            self.update(data)

    def update(self, data):
        """
        Update the mapping with new data.
        """
        for val in data:
            if not isinstance(val, (str, bytes)):
                raise TypeError("Categorical data must be strings or bytes")
            if val not in self._mapping:
                self._mapping[val] = len(self._mapping)

    def __getitem__(self, key):
        return self._mapping[key]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self):
        return len(self._mapping)

    def __repr__(self):
        return f"{type(self).__name__}({self._mapping!r})"


class StrCategoryLocator(Locator):
    """
    Locator for categorical data.
    """

    def __init__(self, units_mapping):
        self._units = units_mapping

    def __call__(self):
        return list(self._units.values())

    def tick_values(self, vmin, vmax):
        return self()


class StrCategoryFormatter(Formatter):
    """
    Formatter for categorical data.
    """

    def __init__(self, units_mapping):
        self._units = units_mapping

    def __call__(self, x, pos=None):
        if x not in self._units.values():
            return ""
        for key, value in self._units.items():
            if value == x:
                return self._text(key)
        return ""

    @staticmethod
    def _text(value):
        """Convert text values into utf-8 or ascii strings."""
        if isinstance(value, (bytes, np.bytes_)):
            value = value.decode(encoding="utf-8")
        return value


units.registry[str] = StrCategoryConverter()
units.registry[np.str_] = StrCategoryConverter()
units.registry[bytes] = StrCategoryConverter()
units.registry[np.bytes_] = StrCategoryConverter()
