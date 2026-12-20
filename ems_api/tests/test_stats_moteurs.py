"""Reprise des infos moteur dans les chapitres et statistiques moteurs des affaires."""
import re


def _affaire(client, client_id, **kw):
    r = client.post("/affaires", json={"client_id": client_id, "nom_projet": "Projet", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _moteur(client, client_id, num_serie, **kw):
    r = client.post("/moteurs", json={"client_id": client_id, "num_serie": num_serie, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _code(a):
    return re.sub(r"\D", "", a["num_affaire"])[-8:]


def test_chapitre_reprend_marque_et_reference(client, client_id):
    a = _affaire(client, client_id)
    _moteur(client, client_id, "S1", marque="SCANIA", ref_constructeur="DI13")
    _moteur(client, client_id, "S2", marque="FPT", ref_constructeur="N67")
    url = f"/affaires/{a['id']}/items"
    it = client.post(url, json={"libelle": "Moteur", "num_serie": "S1"}).json()
    assert (it["marque"], it["reference"]) == ("SCANIA", "DI13")
    # changement de moteur : les infos suivent
    it = client.put(f"{url}/{it['id']}", json={"num_serie": "S2"}).json()
    assert (it["marque"], it["reference"]) == ("FPT", "N67")
    # une saisie manuelle n'est pas écrasée
    it = client.put(f"{url}/{it['id']}", json={"reference": "SPECIAL"}).json()
    assert (it["marque"], it["reference"]) == ("FPT", "SPECIAL")
    it = client.put(f"{url}/{it['id']}", json={"num_serie": "S1"}).json()
    assert (it["marque"], it["reference"]) == ("SCANIA", "SPECIAL")


def test_stats_moteurs(client, client_id):
    a1, a2, a3 = (_affaire(client, client_id, nom_projet=n) for n in ("P1", "P2", "P3"))
    m = _moteur(client, client_id, "M1", marque="Leroy  Somer", code_affaire=_code(a1))
    _moteur(client, client_id, "SE1", marque="ZF", parent_moteur_id=m["id"])
    # le chapitre fait foi sur un code_affaire périmé
    _moteur(client, client_id, "M2", marque="LEROY SOMER", code_affaire=_code(a1))
    client.post(f"/affaires/{a2['id']}/items", json={"libelle": "Moteur", "num_serie": "M2"})
    _moteur(client, client_id, "LIBRE", marque="CAT")

    r = client.get("/affaires/stats/moteurs")
    assert r.status_code == 200, r.text
    d = r.json()
    par_serie = {l["num_serie"]: l for l in d["lignes"]}
    assert set(par_serie) == {"M1", "SE1", "M2"}
    assert par_serie["M1"]["marque"] == par_serie["M2"]["marque"] == "LEROY SOMER"
    assert par_serie["M1"]["affaire_id"] == a1["id"] and par_serie["M2"]["affaire_id"] == a2["id"]
    assert par_serie["SE1"]["sous_ensemble"] and par_serie["SE1"]["affaire_id"] == a1["id"]
    assert par_serie["M1"]["annee"] == _code(a1)[:4] and par_serie["M1"]["client_nom"] == "TEST CLIENT"
    assert d["nb_affaires"] == 3
    assert [x["affaire_id"] for x in d["affaires_sans_moteur"]] == [a3["id"]]


def test_stats_montants_dates_interventions_et_parc(client, client_id):
    a1 = _affaire(client, client_id, prix_ht="37 296,50 €", date_debut="05/03/2026",
                  date_fin_prevue="n/c", charge_affaire="Stéphane ALLAIRE")
    a2 = _affaire(client, client_id, prix_ht="", charge_affaire="Stephane  ALLAIRE")
    m1 = _moteur(client, client_id, "M1", marque="FPT", code_affaire=_code(a1))
    m2 = _moteur(client, client_id, "M2", marque="CAT", code_affaire=_code(a1))
    _moteur(client, client_id, "SE", parent_moteur_id=m1["id"])
    _moteur(client, client_id, "M3", code_affaire=_code(a2))
    _moteur(client, client_id, "LIBRE", marque="ZF")
    r = client.post("/interventions", json={
        "client_id": client_id, "moteur_id": m1["id"],
        "moteurs_supplementaires_json": '[{"id": "%s"}]' % m2["id"]})
    assert r.status_code == 201, r.text

    par = {l["num_serie"]: l for l in client.get("/affaires/stats/moteurs").json()["lignes"]}
    assert set(par) == {"M1", "M2", "SE", "M3"}
    # montant réparti entre moteurs principaux : la somme redonne le prix de l'affaire
    assert [par[k]["part_ht"] for k in ("M1", "M2", "SE", "M3")] == [18648.25, 18648.25, 0, 0]
    assert par["M1"]["date_debut"] == "2026-03-05" and par["M1"]["date_livraison"] == ""
    assert par["M1"]["charge_affaire"] == par["M3"]["charge_affaire"] == "Stéphane ALLAIRE"
    assert [par[k]["nb_interventions"] for k in ("M1", "M2", "SE")] == [1, 1, 0]
    assert par["M1"]["interventions"] == par["M2"]["interventions"] == [r.json()["id"]]  # un seul bon

    parc = client.get("/affaires/stats/moteurs", params={"tout_le_parc": True}).json()["lignes"]
    libre = next(l for l in parc if l["num_serie"] == "LIBRE")
    assert len(parc) == 5 and libre["affaire_id"] is None and libre["client_nom"] == "TEST CLIENT"
