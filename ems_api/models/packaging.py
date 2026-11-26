"""Modèles Packaging et PackagingLigne : bons de livraison (non chiffrés)
rattachés manuellement à une affaire.

Un packaging formalise ce qui part chez le client (ou sur le chantier) :
références, désignations, quantités, n° de série. Les composants sérialisés
affectés à l'affaire (chapitres avec n° de série, moteurs du Parc liés à
l'affaire et leurs sous-ensembles) peuvent être repris automatiquement, cf.
GET /packagings/composants-affaire/{affaire_id}.
"""
from sqlalchemy import Column, String, Integer, Float, DateTime, ForeignKey, func
from sqlalchemy.orm import relationship
from ..database import Base


class Packaging(Base):
    __tablename__ = "packagings"

    id                      = Column(String, primary_key=True, index=True)
    affaire_id              = Column(String, ForeignKey("affaires.id"), nullable=True, index=True)
    num_bl                  = Column(String, nullable=False, unique=True, index=True)
    statut                  = Column(String, default="Brouillon", index=True)
    # Destinataire (pré-rempli depuis l'adresse de livraison de l'affaire)
    destinataire_nom        = Column(String, default="")
    destinataire_rue        = Column(String, default="")
    destinataire_code_postal = Column(String, default="")
    destinataire_ville      = Column(String, default="")
    destinataire_pays       = Column(String, default="France")
    destinataire_contact    = Column(String, default="")
    destinataire_tel        = Column(String, default="")
    destinataire_email      = Column(String, default="")
    # Expéditeur côté EMS (personne qui prépare / signe le BL)
    expediteur_nom          = Column(String, default="")
    expediteur_email        = Column(String, default="")
    expediteur_tel          = Column(String, default="")
    # Expédition
    date_expedition         = Column(String, default="")   # JJ/MM/AAAA
    date_livraison_prevue   = Column(String, default="")   # JJ/MM/AAAA
    transporteur            = Column(String, default="")
    num_suivi               = Column(String, default="")
    nb_colis                = Column(Integer, default=0)
    poids_total             = Column(String, default="")   # texte libre (ex. « 1 250 kg »)
    dimensions              = Column(String, default="")   # texte libre (ex. « 2 palettes 120x80 »)
    observations            = Column(String, default="")   # imprimées sur le BL
    notes                   = Column(String, default="")   # internes, non imprimées
    date_generation         = Column(DateTime(timezone=True))
    pdf_path                = Column(String, default="")
    version                 = Column(Integer, default=1)
    created_at              = Column(DateTime(timezone=True), server_default=func.now())
    updated_at              = Column(DateTime(timezone=True), server_default=func.now(),
                                     onupdate=func.now())

    affaire = relationship("Affaire", backref="packagings")
    lignes  = relationship("PackagingLigne", back_populates="packaging",
                           cascade="all, delete-orphan",
                           order_by="PackagingLigne.ordre")


class PackagingLigne(Base):
    __tablename__ = "packagings_lignes"

    id            = Column(String, primary_key=True, index=True)
    packaging_id  = Column(String, ForeignKey("packagings.id"), index=True)
    piece_id      = Column(String, ForeignKey("pieces.id"), nullable=True, index=True)
    reference     = Column(String, default="")
    libelle       = Column(String, default="")
    num_serie     = Column(String, default="")
    quantite      = Column(Float, default=1.0)
    colis         = Column(String, default="")   # n° / repère du colis
    # Provenance de la ligne : "" (saisie manuelle), "chapitre" ou "moteur"
    origine       = Column(String, default="")
    ordre         = Column(Integer, default=0)
    created_at    = Column(DateTime(timezone=True), server_default=func.now())
    updated_at    = Column(DateTime(timezone=True), server_default=func.now(),
                           onupdate=func.now())

    packaging = relationship("Packaging", back_populates="lignes")
