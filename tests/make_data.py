"""Writes a tiny made-up data folder with the same layout as the real one."""
from pathlib import Path

HEADERS = {
    "patients": "Id,BIRTHDATE,DEATHDATE,SSN,DRIVERS,PASSPORT,PREFIX,FIRST,LAST,SUFFIX,MAIDEN,MARITAL,RACE,ETHNICITY,"
                "GENDER,BIRTHPLACE,ADDRESS,CITY,STATE,COUNTY,ZIP,LAT,LON,HEALTHCARE_EXPENSES,HEALTHCARE_COVERAGE",
    "conditions": "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
    "medications": "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION,BASE_COST,PAYER_COVERAGE,DISPENSES,TOTALCOST,"
                   "REASONCODE,REASONDESCRIPTION",
    "observations": "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
}


def patient(id: str, birth: str = "1960-05-01", gender: str = "F", death: str = "") -> str:
    return (f"{id},{birth},{death},999-00-{id},S{id},X{id},Mr.,Testfirst{id},Testlast{id},,,M,white,nonhispanic,{gender},Boston,"
            f"{id} Test Street,Boston,Massachusetts,Suffolk County,02101,42.1,-71.1,100.00,50.00")


def condition(id: str, start: str = "2010-01-01", stop: str = "", code: str = "44054006") -> str:
    return f"{start},{stop},{id},visit-{id},{code},Test condition"


def drug(id: str, start: str = "2012-01-01T08:00:00Z", stop: str = "", name: str = "Metformin 500 MG Oral Tablet") -> str:
    return f"{start},{stop},{id},payer,visit-{id},860975,{name},1.00,0.00,1,1.00,,"


def lab(id: str, value: str = "6.5", unit: str = "%", date: str = "2015-03-01T09:00:00Z", code: str = "4548-4") -> str:
    return f"{date},{id},visit-{id},{code},Test lab,{value},{unit},numeric"


def write_folder(folder: Path, **rows: list[str]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name, header in HEADERS.items():
        text = "\n".join([header, *rows.get(name, [])]) + "\n"
        (folder / f"{name}.csv").write_text(text, encoding="utf-8", newline="\n")
    return folder
