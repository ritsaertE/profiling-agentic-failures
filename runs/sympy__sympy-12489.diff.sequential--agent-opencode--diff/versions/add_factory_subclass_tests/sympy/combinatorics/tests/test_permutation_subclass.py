from sympy.combinatorics import Permutation


class PermutationSubclass(Permutation):
    pass


def test_from_sequence_returns_subclass():
    result = PermutationSubclass.from_sequence([3, 1, 2])
    assert isinstance(result, PermutationSubclass)


def test_from_inversion_vector_returns_subclass():
    result = PermutationSubclass.from_inversion_vector([3, 2, 1, 0, 0])
    assert isinstance(result, PermutationSubclass)


def test_unrank_lex_returns_subclass():
    result = PermutationSubclass.unrank_lex(5, 10)
    assert isinstance(result, PermutationSubclass)


def test_unrank_nonlex_returns_subclass():
    result = PermutationSubclass.unrank_nonlex(4, 5)
    assert isinstance(result, PermutationSubclass)


def test_unrank_trotterjohnson_returns_subclass():
    result = PermutationSubclass.unrank_trotterjohnson(5, 10)
    assert isinstance(result, PermutationSubclass)


def test_josephus_returns_subclass():
    result = PermutationSubclass.josephus(3, 6, 2)
    assert isinstance(result, PermutationSubclass)


def test_random_returns_subclass():
    result = PermutationSubclass.random(4)
    assert isinstance(result, PermutationSubclass)


def test_rmul_with_af_returns_subclass():
    p = PermutationSubclass([1, 0, 2])
    q = PermutationSubclass([0, 2, 1])
    result = PermutationSubclass.rmul_with_af(p, q)
    assert isinstance(result, PermutationSubclass)
