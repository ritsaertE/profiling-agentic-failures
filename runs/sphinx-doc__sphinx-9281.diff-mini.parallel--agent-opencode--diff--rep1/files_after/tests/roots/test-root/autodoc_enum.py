import enum


class MyEnum(enum.Enum):
    ValueA = 10


def ugly_enum_func(e: MyEnum = MyEnum.ValueA) -> None:
    pass
