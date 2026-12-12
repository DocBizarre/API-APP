"""Échéancier de facturation unique pour une affaire à plusieurs lots."""
import json

from shared.affaire_pdf import build_affaire_html, build_bon_facturation_html

STADES = [{"stade": "Acompte", "pourcentage": "30"}, {"stade": "Solde", "pourcentage": "70"}]


def _affaire(ech_lot, ech_globales):
    return {"num_affaire": "AMOT20260001", "prix_ht": "30000,00", "exonere_tva": 0,
            "lots_vendus": json.dumps([
                {"id": "l1", "libelle": "LOT_A", "prix_ht": "10000", "echeances": ech_lot},
                {"id": "l2", "libelle": "LOT_B", "prix_ht": "20000", "echeances": ech_lot}]),
            "echeances_facturation": json.dumps(ech_globales)}


def _texte(html):
    return html.replace("\xa0", " ").replace("\u202f", " ").replace("&nbsp;", " ")


def test_pdf_echeancier_unique():
    h = _texte(build_affaire_html(_affaire([], STADES), []))
    assert "LOT_A" in h and "LOT_B" in h
    assert "(ENSEMBLE DES LOTS)" in h and "(PAR LOT)" not in h
    assert "10 800,00" in h                      # 30 % de 36 000 € TTC
    assert h.count("Acompte") == 1


def test_pdf_echeancier_par_lot_inchange():
    h = _texte(build_affaire_html(_affaire(STADES, []), []))
    assert "(PAR LOT)" in h and "(ENSEMBLE DES LOTS)" not in h
    assert h.count("Acompte") == 2


def test_bon_facturation_sur_le_total():
    h = _texte(build_bon_facturation_html(_affaire([], STADES), STADES[0], 0))
    assert "9 000,00" in h and "10 800,00" in h   # 30 % de 30 000 € HT, puis TTC


def test_enregistrement_conserve(client, client_id):
    a = _affaire([], STADES)
    r = client.post("/affaires", json={"client_id": client_id, "nom_projet": "P", "prix_ht": a["prix_ht"],
                                       "lots_vendus": a["lots_vendus"],
                                       "echeances_facturation": a["echeances_facturation"]})
    assert r.status_code == 201, r.text
    # Un redémarrage (migrations) ne doit pas redistribuer l'échéancier unique
    from ems_api.database import init_db
    init_db()
    relu = client.get(f"/affaires/{r.json()['id']}").json()
    assert json.loads(relu["echeances_facturation"]) == STADES
    assert [l["echeances"] for l in json.loads(relu["lots_vendus"])] == [[], []]
