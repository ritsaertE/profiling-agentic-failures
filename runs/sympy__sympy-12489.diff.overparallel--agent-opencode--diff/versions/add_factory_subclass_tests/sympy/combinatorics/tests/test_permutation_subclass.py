from sympy.combinatorics import Permutation


class PermutationSubclass(Permutation):
    pass


def test_class_factories_return_subclass():
    assert isinstance(
        PermutationSubclass.transposition(0, 1), PermutationSubclass)
    assert isinstance(
        PermutationSubclass.from_sequence([1, 0]), PermutationSubclass)
    assert isinstance(
        PermutationSubclass.from_inversion_vector([1, 0]),
        PermutationSubclass)
    assert isinstance(
        PermutationSubclass.unrank_lex(4, 5), PermutationSubclass)
    assert isinstance(
        PermutationSubclass.unrank_nonlex(4, 5), PermutationSubclass)
    assert isinstance(
        PermutationSubclass.unrank_trotterjohnson(5, 10),
        PermutationSubclass)
    assert isinstance(
        PermutationSubclass.josephus(3, 6), PermutationSubclass)
    assert isinstance(
        PermutationSubclass.rmul_with_af(
            PermutationSubclass([1, 0]), PermutationSubclass([0, 1])),
        PermutationSubclass)


def test_random_factory_returns_subclass():
    assert isinstance(PermutationSubclass.random(4), PermutationSubclass)
