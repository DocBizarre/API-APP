"""Module Packaging : bons de livraison non chiffrés rattachés à une affaire."""


def _affaire(client, client_id, **kw):
    body = {"client_id": client_id, "nom_projet": "Remotorisation",
            "livraison_nom": "CHANTIER NAVAL", "livraison_ville": "Lorient",
            "transporteur": "GEODIS"}
    body.update(kw)
    r = client.post("/affaires", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _code(num_affaire):
    import re
    return re.sub(r"\D", "", num_affaire)[-8:]


def test_crud_et_numerotation(client, client_id):
    a = _affaire(client, client_id)
    r = client.post("/packagings", json={"affaire_id": a["id"], "lignes": [
        {"reference": "KIT-1", "libelle": "Kit de visserie", "quantite": 3},
        {"reference": "", "libelle": "", "num_serie": ""},   # ligne vide ignorée
    ]})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["num_bl"].startswith("BL-") and p["statut"] == "Brouillon"
    assert p["affaire_num"] == a["num_affaire"] and p["client_nom"] == "TEST CLIENT"
    # destinataire / transporteur repris de l'affaire
    assert p["destinataire_nom"] == "CHANTIER NAVAL" and p["destinataire_ville"] == "Lorient"
    assert p["transporteur"] == "GEODIS"
    assert p["nb_lignes"] == 1 and p["lignes"][0]["quantite"] == 3

    p2 = client.post("/packagings", json={"affaire_id": a["id"]}).json()
    assert p2["num_bl"] != p["num_bl"]

    r = client.put(f"/packagings/{p['id']}", json={"statut": "Expédié", "nb_colis": 2, "lignes": [
        {"reference": "KIT-1", "libelle": "Kit", "quantite": 1, "colis": "1"},
        {"libelle": "Moteur", "num_serie": "SN-9", "colis": "2"},
    ]})
    assert r.status_code == 200, r.text
    u = r.json()
    assert u["statut"] == "Expédié" and u["nb_colis"] == 2 and u["nb_series"] == 1
    assert [l["colis"] for l in u["lignes"]] == ["1", "2"]

    assert len(client.get("/packagings", params={"affaire_id": a["id"]}).json()) == 2
    assert [x["id"] for x in client.get("/packagings", params={"search": "SN-9"}).json()] == [p["id"]]
    assert client.delete(f"/packagings/{p['id']}").status_code == 204
    assert client.get(f"/packagings/{p['id']}").status_code == 404


def test_affaire_inconnue_refusee(client):
    assert client.post("/packagings", json={"affaire_id": "nope"}).status_code == 404


def test_composants_serialises_de_l_affaire(client, client_id):
    a = _affaire(client, client_id)
    code = _code(a["num_affaire"])
    # Moteur lié par code_affaire, avec un sous-ensemble
    m = client.post("/moteurs", json={"client_id": client_id, "num_serie": "MOT-1",
                                      "marque": "BAUDOUIN", "type_moteur": "6M26",
                                      "ref_constructeur": "REF-MOT", "code_affaire": code}).json()
    # La typologie (secteur) d'un moteur principal n'entre pas dans la désignation
    b = _affaire(client, client_id)
    client.post("/moteurs", json={"client_id": client_id, "num_serie": "MOT-B", "marque": "SCANIA",
                                  "type_moteur": "DI13", "typologie": "PECHE",
                                  "code_affaire": _code(b["num_affaire"])})
    comps_b = client.get(f"/packagings/composants-affaire/{b['id']}").json()
    assert [c["libelle"] for c in comps_b] == ["Moteur SCANIA DI13"]
    client.post("/moteurs", json={"client_id": client_id, "num_serie": "INV-1",
                                  "typologie": "Inverseur", "marque": "TWIN DISC",
                                  "parent_moteur_id": m["id"]})
    # Moteur non lié : ne doit pas apparaître
    client.post("/moteurs", json={"client_id": client_id, "num_serie": "AUTRE-1"})
    # Chapitres : un avec n° de série (référence un moteur existant), un sans
    client.post(f"/affaires/{a['id']}/items", json={"type_item": "Alternateur",
                                                    "libelle": "Alternateur 400 kVA",
                                                    "reference": "ALT-400", "num_serie": "ALT-1"})
    client.post(f"/affaires/{a['id']}/items", json={"type_item": "Moteur principal",
                                                    "libelle": "Moteur bâbord", "num_serie": "MOT-1"})
    client.post(f"/affaires/{a['id']}/items", json={"type_item": "Étude", "libelle": "Sans série"})

    r = client.get(f"/packagings/composants-affaire/{a['id']}")
    assert r.status_code == 200, r.text
    comps = r.json()
    series = [c["num_serie"] for c in comps]
    assert series == ["ALT-1", "MOT-1", "INV-1"]           # sans doublon, sous-ensemble après son moteur
    alt, mot, inv = comps
    assert alt["reference"] == "ALT-400" and alt["origine"] == "chapitre"
    assert mot["libelle"] == "Moteur bâbord" and mot["reference"] == "REF-MOT"  # réf. complétée depuis le Parc
    assert inv["libelle"] == "Inverseur TWIN DISC" and inv["origine"] == "moteur"

    # Création avec reprise automatique des composants
    p = client.post("/packagings", json={"affaire_id": a["id"], "auto_composants": True}).json()
    assert [l["num_serie"] for l in p["lignes"]] == series
    assert all(l["quantite"] == 1 for l in p["lignes"])


def test_pdf_html_non_chiffre():
    from shared.affaire_pdf import build_bon_livraison_html
    html = build_bon_livraison_html(
        {"num_bl": "BL-2026-0001", "destinataire_nom": "CHANTIER", "nb_colis": 2},
        [{"reference": "R1", "libelle": "Moteur", "num_serie": "SN-1", "quantite": 1, "colis": "A"}],
        affaire={"num_affaire": "AMOT20260001", "client_nom": "CLIENT X"})
    assert "Bon de livraison" in html and "SN-1" in html and "CLIENT X" in html
    assert "Colis" in html
    for chiffrage in ("PU HT", "Montant", "Total HT", "TVA 20"):
        assert chiffrage not in html


def test_pdf_coordonnees_client_et_ordre_des_colonnes():
    from shared.affaire_pdf import build_bon_livraison_html
    aff = {"num_affaire": "AMOT20260001", "client_nom": "CLIENT X", "num_commande_client": "PO-77",
           "client_adresse": "1 quai Nord\n56100 Lorient", "client_contact": "M. Fiche",
           "client_telephone": "0102", "client_email": "fiche@x.fr", "interlocuteurs_client": "[]"}
    html = build_bon_livraison_html({"num_bl": "BL-1"}, [], affaire=aff)
    for attendu in ("1 quai Nord", "56100 Lorient", "Contact : M. Fiche", "0102", "fiche@x.fr", "PO-77"):
        assert attendu in html
    assert html.index(">Référence<") < html.index(">Désignation<") < html.index(">Qté<") < html.index(">N° de série<")
    # l'interlocuteur de l'affaire prime sur la fiche client
    aff["interlocuteurs_client"] = '[{"nom": "Mme Affaire", "telephone": "0607", "email": ""}]'
    html = build_bon_livraison_html({"num_bl": "BL-1"}, [], affaire=aff)
    assert "Contact : Mme Affaire" in html and "M. Fiche" not in html
    # bon sans affaire : pas d'erreur
    assert "BL-1" in build_bon_livraison_html({"num_bl": "BL-1"}, [])
