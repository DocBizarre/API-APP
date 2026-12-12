"""Bon atelier (PDF technique) et accusé de réception client : contenus différenciés."""
import json

from shared.affaire_pdf import build_affaire_html


def _champ(libelle, valeur, destination=None):
    d = {"style": "text", "libelle": libelle, "valeur": valeur, "unite": ""}
    if destination:
        d["destination"] = destination
    return d


def _item(libelle, *champs):
    return {"libelle": libelle, "type_item": "", "details_json": json.dumps(list(champs))}


AFFAIRE = {"num_affaire": "AMOT20260001", "nom_projet": "Projet"}
ITEMS = [
    _item("Moteur", _champ("Commun", "VAL_COMMUNE"),
          _champ("Consigne", "VAL_ATELIER", "atelier"), _champ("Offre", "VAL_CLIENT", "ar")),
    _item("CHAP_INTERNE", _champ("Outillage", "VAL_OUTIL", "atelier")),
    _item("CHAP_VIDE"),
]


def _html(pdf_type, items=ITEMS):
    return build_affaire_html(AFFAIRE, items, pdf_type=pdf_type)


def test_bon_atelier():
    h = _html("technique")
    assert "VAL_COMMUNE" in h and "VAL_ATELIER" in h and "CHAP_INTERNE" in h
    assert "VAL_CLIENT" not in h
    assert "TRAVAUX (3)" in h


def test_accuse_reception_client():
    h = _html("accuse_reception")
    assert "VAL_COMMUNE" in h and "VAL_CLIENT" in h and "CHAP_VIDE" in h
    assert "VAL_ATELIER" not in h and "VAL_OUTIL" not in h
    assert "CHAP_INTERNE" not in h          # tous ses champs sont réservés à l'atelier
    assert "TRAVAUX (2)" in h


def test_pdf_complet_montre_tout():
    h = _html("complet")
    for v in ("VAL_COMMUNE", "VAL_ATELIER", "VAL_CLIENT", "VAL_OUTIL", "TRAVAUX (3)"):
        assert v in h


def test_saisies_existantes_inchangees():
    """Sans destination (chapitres déjà saisis), les deux documents montrent tout."""
    items = [_item("Moteur", _champ("A", "VAL_A"), _champ("B", "VAL_B"))]
    for t in ("technique", "accuse_reception"):
        h = _html(t, items)
        assert "VAL_A" in h and "VAL_B" in h


def test_aucun_chapitre_visible():
    assert "CHAPITRES / TRAVAUX" not in _html("accuse_reception", [ITEMS[1]])
