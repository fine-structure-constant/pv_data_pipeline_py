from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import requests


BASE_URL = "https://pubchem.ncbi.nlm.nih.gov/rest/pug"


@dataclass(frozen=True)
class PubChemHit:
    pubchem_id: str
    smiles: str | None
    molecular_formula: str | None
    molecular_weight: str | None
    iupac_name: str | None
    query: str
    query_type: str


def _get_json(url: str, timeout: int) -> dict[str, Any] | None:
    try:
        response = requests.get(url, timeout=timeout)
    except requests.RequestException:
        return None
    if response.status_code >= 400:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _cid_from_payload(payload: dict[str, Any] | None) -> int | None:
    if not payload:
        return None
    cids = payload.get("IdentifierList", {}).get("CID", [])
    if not cids:
        return None
    return int(cids[0])


def _properties_for_cid(cid: int | str, timeout: int) -> dict[str, Any] | None:
    fields = "CanonicalSMILES,IsomericSMILES,MolecularFormula,MolecularWeight,IUPACName"
    url = f"{BASE_URL}/compound/cid/{cid}/property/{fields}/JSON"
    payload = _get_json(url, timeout=timeout)
    props = payload.get("PropertyTable", {}).get("Properties", []) if payload else []
    return props[0] if props else None


def _hit_from_cid(cid: int | str, query: str, query_type: str, timeout: int) -> PubChemHit | None:
    props = _properties_for_cid(cid, timeout=timeout)
    if not props:
        return None
    smiles = props.get("IsomericSMILES") or props.get("CanonicalSMILES")
    if not smiles:
        return None
    return PubChemHit(
        pubchem_id=str(props.get("CID") or cid),
        smiles=str(smiles),
        molecular_formula=_clean_property(props.get("MolecularFormula")),
        molecular_weight=_clean_property(props.get("MolecularWeight")),
        iupac_name=_clean_property(props.get("IUPACName")),
        query=query,
        query_type=query_type,
    )


def _clean_property(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _looks_like_cas(value: str) -> bool:
    return bool(re.fullmatch(r"\d{2,7}-\d{2}-\d", value.strip()))


def _query_cid_by_name(name: str, timeout: int) -> int | None:
    url = f"{BASE_URL}/compound/name/{quote(name.strip(), safe='')}/cids/JSON"
    return _cid_from_payload(_get_json(url, timeout=timeout))


def _query_cid_by_cas(cas_number: str, timeout: int) -> int | None:
    cas = cas_number.strip()
    url = f"{BASE_URL}/compound/xref/RN/{quote(cas, safe='')}/cids/JSON"
    cid = _cid_from_payload(_get_json(url, timeout=timeout))
    if cid is not None:
        return cid
    return _query_cid_by_name(cas, timeout=timeout)


def _candidate_names(entry: dict[str, Any]) -> list[str]:
    values = [
        entry.get("additive_abbreviation"),
    ]
    candidates: list[str] = []
    for value in values:
        if not value:
            continue
        text = str(value).strip()
        if _is_usable_name_query(text):
            candidates.append(text)
    return _dedupe(candidates)


def _is_usable_name_query(text: str) -> bool:
    lowered = text.strip().lower()
    if len(lowered) < 2:
        return False
    blocked = {
        "none",
        "null",
        "na",
        "n/a",
        "unknown",
        "additive",
        "dopant",
        "passivation",
        "passivator",
        "surface passivation",
        "solvent",
    }
    if lowered in blocked:
        return False
    if len(lowered.split()) > 8:
        return False
    return True


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    output = []
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        output.append(value)
    return output


def lookup_entry(entry: dict[str, Any], timeout: int = 20, delay_seconds: float = 0.2) -> PubChemHit | None:
    pubchem_id = entry.get("pubchem_id")
    if pubchem_id:
        hit = _hit_from_cid(str(pubchem_id).strip(), query=str(pubchem_id), query_type="pubchem_id", timeout=timeout)
        if hit:
            return hit
        time.sleep(delay_seconds)

    cas_number = entry.get("cas_number")
    if cas_number and _looks_like_cas(str(cas_number)):
        cid = _query_cid_by_cas(str(cas_number), timeout=timeout)
        if cid is not None:
            hit = _hit_from_cid(cid, query=str(cas_number), query_type="cas_number", timeout=timeout)
            if hit:
                return hit
        time.sleep(delay_seconds)

    for name in _candidate_names(entry):
        cid = _query_cid_by_name(name, timeout=timeout)
        if cid is None:
            time.sleep(delay_seconds)
            continue
        hit = _hit_from_cid(cid, query=name, query_type="name", timeout=timeout)
        if hit:
            return hit
        time.sleep(delay_seconds)

    return None
