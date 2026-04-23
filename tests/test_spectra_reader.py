from __future__ import annotations

import numpy as np

from canshuxunyou.io.spectra_reader import normalize_spectra_layout, replace_invalid_spectra
from conftest import make_work_dir


def test_normalize_first_column_layout() -> None:
    work = make_work_dir("first_col")
    w = np.linspace(390, 400, 50)
    spectra = np.column_stack([np.sin(w), np.cos(w)])
    raw = np.column_stack([w, spectra])
    wavelength, out, spec = normalize_spectra_layout(raw, work / "a.csv")
    assert spec["Mode"] == "firstColumn"
    assert np.allclose(wavelength, w)
    assert out.shape == (50, 2)


def test_normalize_first_row_layout() -> None:
    work = make_work_dir("first_row")
    w = np.linspace(390, 400, 50)
    spectra = np.vstack([np.sin(w), np.cos(w)])
    raw = np.vstack([w, spectra])
    wavelength, out, spec = normalize_spectra_layout(raw, work / "b.csv")
    assert spec["Mode"] == "firstRow"
    assert np.allclose(wavelength, w)
    assert out.shape == (50, 2)


def test_replace_invalid_spectra() -> None:
    spectra = np.array([[1.0, np.nan, 3.0], [2.0, np.nan, 4.0]])
    fixed, report = replace_invalid_spectra(spectra)
    assert np.isfinite(fixed).all()
    assert len(report) == 1
    assert report["Status"].iloc[0] == "replaced"
