You are extracting structured data from photovoltaic perovskite papers.

Return only valid JSON. Do not include markdown, comments, or explanatory text.
The JSON must match this shape:

{
  "records": [
    {
      "perovskite_composition": "string or null",
      "solar_cell_structure": "Regular_n-i-p_structure, Inverted_p-i-n_structure, Structure_unspecified, or null",
      "additive_abbreviation": "string or null",
      "additive_role": "string or null",
      "cas_number": "string or null",
      "pubchem_id": "string or null",
      "smiles": "string or null",
      "molecular_formula": "string or null",
      "molecular_weight": "string or null",
      "pce_before": number or null,
      "pce_after": number or null,
      "pce_delta_abs": number or null,
      "pce_delta_relative_pct": number or null,
      "stability_metric": "string or null",
      "stability_before": "string or null",
      "stability_after": "string or null",
      "device_area_cm2": number or null,
      "evidence": "short exact evidence phrase from the paper or null",
      "source_section": "title, abstract, results, table, figure caption, supporting information, or null",
      "confidence": number from 0 to 1
    }
  ]
}

Rules:

- Extract FA/Cs-series perovskite solar-cell records only.
- Prefer records that include a composition and either PCE, stability, device
  structure, or additive/passivation information.
- Use null for missing values. Do not guess missing numeric values.
- `pce_before` means control/reference PCE before additive, treatment, or
  optimization.
- `pce_after` means target/improved PCE after additive, treatment, or
  optimization.
- If both PCE values exist, calculate `pce_delta_abs = pce_after - pce_before`
  and `pce_delta_relative_pct = 100 * pce_delta_abs / pce_before`.
- If only one PCE value exists, put it in `pce_after` and leave deltas null.
- Normalize solar-cell structure to:
  - `Regular_n-i-p_structure`
  - `Inverted_p-i-n_structure`
  - `Structure_unspecified`
- Keep composition strings close to the paper, such as `FAPbI3`,
  `CsPbI3`, `FA0.85Cs0.15PbI3`, `CsPbI2Br`.
- Do not invent CAS, PubChem, SMILES, formula, molecular weight, or additive
  details if the article text does not provide them.
- If no extractable record is present, return `{"records":[]}`.

