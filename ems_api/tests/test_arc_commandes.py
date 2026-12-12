"""Accusé de réception de commande (ARC) des bons de commande."""


def test_champs_arc_enregistres(client):
    b = client.post("/bons-commande", json={"fournisseur_nom": "ZF", "statut": "Confirmé",
                                            "num_arc": "ARC-778", "date_arc": "10/12/2026",
                                            "lignes": []}).json()
    assert (b["statut"], b["num_arc"], b["date_arc"]) == ("Confirmé", "ARC-778", "10/12/2026")
    r = client.put(f"/bons-commande/{b['id']}", json={"num_arc": "ARC-779"})
    assert r.json()["num_arc"] == "ARC-779" and r.json()["date_arc"] == "10/12/2026"


def test_poste_pas_a_jour_ne_perd_rien(client):
    """Une ancienne page ne connaît ni l'ARC ni son libellé : elle renvoie « Confirmé »
    sans num_arc/date_arc, qui doivent être conservés."""
    b = client.post("/bons-commande", json={"fournisseur_nom": "ZF", "statut": "Confirmé",
                                            "num_arc": "X1", "date_arc": "10/12/2026", "lignes": []}).json()
    r = client.put(f"/bons-commande/{b['id']}", json={"statut": b["statut"], "notes": "n"}).json()
    assert (r["statut"], r["num_arc"], r["date_arc"]) == ("Confirmé", "X1", "10/12/2026")
