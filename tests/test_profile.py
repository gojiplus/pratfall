from pratfall.profile import profile


class _FakeSeries:
    def __init__(self, mapping):
        self._mapping = mapping

    def items(self):
        return self._mapping.items()


class _FakeNAFrame:
    def __init__(self, na_map):
        self._na_map = na_map

    def sum(self):
        return _FakeSeries(self._na_map)


class _FakeDataFrame:
    def __init__(self):
        self.shape = (1000, 3)
        self.columns = ["id", "income", "name"]
        self.dtypes = _FakeSeries(
            {"id": "int64", "income": "float64", "name": "object"}
        )

    def isna(self):
        return _FakeNAFrame({"id": 0, "income": 12, "name": 3})


class _FakeArray:
    def __init__(self, vals):
        self._vals = vals
        self.shape = (len(vals),)
        self.ndim = 1
        self.dtype = "float64"
        self.size = len(vals)

    def ravel(self):
        return self._vals


def test_profile_dataframe_duck_typed_without_raw_values():
    summary = profile(_FakeDataFrame())
    assert summary["shape"] == [1000, 3]
    assert summary["dtypes"] == {"id": "int64", "income": "float64", "name": "object"}
    assert summary["na_counts"] == {"income": 12, "name": 3}


def test_profile_array_detects_nan_and_inf():
    arr = _FakeArray([1.0, float("nan"), float("inf")])
    summary = profile(arr)
    assert summary["shape"] == [3]
    assert summary["dtype"] == "float64"
    assert summary["has_nan"] is True
    assert summary["has_inf"] is True


def test_profile_string_never_leaks_contents():
    secret = "John Doe SSN 123-45-6789"
    summary = profile(secret)
    assert summary == {"type": "str", "len": len(secret)}
    assert "John" not in str(summary)


def test_profile_mapping_and_sequence():
    m = profile({"a": 1, "b": "secret_val"})
    assert m["len"] == 2
    assert m["sample_keys"] == ["a", "b"]
    assert "secret_val" not in str(m)

    seq = profile([1, 2, "x"])
    assert seq == {"type": "list", "len": 3, "elem_types": ["int", "str"]}
