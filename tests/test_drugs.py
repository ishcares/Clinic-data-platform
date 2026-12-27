import pytest

from cdp.drugs import generic_name


@pytest.mark.parametrize("description, expected", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", "metformin"),
    ("amLODIPine 2.5 MG Oral Tablet", "amlodipine"),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "albuterol"),
    ("sacubitril 97 MG / valsartan 103 MG Oral Tablet", "sacubitril / valsartan"),
    ("Carbamazepine[Tegretol]", "carbamazepine"),
    ("ferrous sulfate 325 MG Oral Tablet", "ferrous sulfate"),
    ("Morphine Sulfate 5 MG/ML Injection", "morphine"),
    ("Yaz 28 Day Pack", "drospirenone / ethinyl estradiol"),
    ("Brand New Drug 10 MG Oral Tablet", "brand new drug"),
])
def test_generic_name(description, expected):
    assert generic_name(description) == expected
