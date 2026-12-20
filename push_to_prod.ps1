# ============================================================
# EMS - Push dev -> prod
# Usage : .\push_to_prod.ps1
# ============================================================
#
# Ce script :
# 1. Verifie que tu es dans le bon repertoire
# 2. Sauvegarde la DB de prod (rollback possible)
# 3. Copie le code vers le serveur (sans la DB, sans les logs, sans le cache)
# 4. Redemarre proprement le service sur le serveur
# 5. Verifie que le serveur repond apres redeploiement
#
# Pre-requis :
# - Le partage \\EMSVMA001\EMS_install doit exister et etre accessible en ecriture
# - PSRemoting active sur le serveur (Enable-PSRemoting -Force depuis le serveur)
#   Sinon le redemarrage devra se faire manuellement en RDP

# Options :
#   -Server 192.168.1.10   cible (IP par defaut : le nom EMSVMA001 n'est pas
#                          resolu hors du reseau local, ex. via VPN)
#   -AskCredential         demande un compte du domaine EMS pour PSRemoting
#                          (necessaire hors domaine : poste perso, VPN...)
param(
    [string]$Server = "192.168.1.10",
    [switch]$AskCredential
)

# ----- Configuration (modifiable si necessaire) -----
$DEV_PATH    = $PSScriptRoot          # dossier contenant ce script (= racine du depot)
$SERVER_NAME = $Server
$SERVER_IP   = "192.168.1.10"
$SERVER_PORT = "8765"
$SHARE_PATH  = "\\$SERVER_NAME\EMS_install"

$remoteArgs = @{ ComputerName = $SERVER_NAME; ErrorAction = "Stop" }
if ($AskCredential) {
    # Saisie dans le terminal : la fenetre de Get-Credential reste parfois
    # invisible (terminal VS Code) et le script semble alors bloque.
    Write-Host "Compte du domaine EMS (redemarrage du service sur $SERVER_NAME)" -ForegroundColor Cyan
    $compte = Read-Host "  Utilisateur (DOMAINE\identifiant)"
    if (-not $compte) { Write-Host "  [ERREUR] Utilisateur vide" -ForegroundColor Red; exit 1 }
    $motDePasse = Read-Host "  Mot de passe (rien ne s'affiche ou des *)" -AsSecureString
    $remoteArgs.Credential = New-Object System.Management.Automation.PSCredential($compte, $motDePasse)

    # Verifie le compte AVANT toute copie : sinon le code serait copie sans
    # pouvoir redemarrer le service.
    Write-Host "  Test de la connexion au serveur..."
    try {
        $tache = Invoke-Command @remoteArgs -ScriptBlock { schtasks /query /tn "EMS_API" | Out-Null; $LASTEXITCODE }
    } catch {
        Write-Host "  [ERREUR] Connexion refusee, rien n'a ete modifie sur le serveur :" -ForegroundColor Red
        Write-Host "  $_" -ForegroundColor Red
        exit 1
    }
    if ($tache -ne 0) {
        Write-Host "  [ERREUR] Tache EMS_API introuvable sur le serveur, rien n'a ete modifie." -ForegroundColor Red
        exit 1
    }
    Write-Host "  [OK] Connexion au serveur validee" -ForegroundColor Green
}

# Couleurs pour la lisibilite
function Write-Step    { Write-Host ""; Write-Host "===== $args =====" -ForegroundColor Cyan }
function Write-Ok      { Write-Host "  [OK] $args" -ForegroundColor Green }
function Write-WarnMsg { Write-Host "  [WARN] $args" -ForegroundColor Yellow }
function Write-ErrMsg  { Write-Host "  [ERREUR] $args" -ForegroundColor Red }

# ----- 0. Verifications prealables -----
Write-Step "Verifications prealables"

if (-not (Test-Path "$DEV_PATH\ems_api\main.py")) {
    Write-ErrMsg "Repertoire dev introuvable : $DEV_PATH"
    Write-ErrMsg "Modifie la variable DEV_PATH en haut du script."
    exit 1
}
Write-Ok "Repertoire dev OK"

if (-not (Test-Path $SHARE_PATH)) {
    Write-ErrMsg "Partage serveur inaccessible : $SHARE_PATH"
    Write-ErrMsg "Verifie que le partage EMS_install existe sur le serveur."
    Write-ErrMsg "Hors domaine (VPN), connecte-le d'abord avec ton compte EMS :"
    Write-ErrMsg "  net use $SHARE_PATH /user:DOMAINE\identifiant *"
    exit 1
}
Write-Ok "Partage serveur accessible"

# Test que le serveur repond actuellement (pour pouvoir comparer apres)
$serverWasResponding = $false
try {
    $null = Invoke-WebRequest "http://${SERVER_IP}:$SERVER_PORT/health" -UseBasicParsing -TimeoutSec 5
    $serverWasResponding = $true
    Write-Ok "Serveur actuel repond"
} catch {
    Write-WarnMsg "Serveur actuel ne repond pas (probablement deja casse, on continue)"
}

# ----- 1. Sauvegarde DB prod -----
Write-Step "Sauvegarde de la DB de prod"

$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$dbBackupName = "ems.db.backup_$timestamp"

try {
    Copy-Item "$SHARE_PATH\ems_api\data\ems.db" "$SHARE_PATH\ems_api\data\$dbBackupName" -ErrorAction Stop
    # Base en mode WAL : les dernieres saisies peuvent n'etre que dans ems.db-wal.
    # Copie sous le nom attendu par SQLite (<sauvegarde>-wal) pour etre relue avec.
    if (Test-Path "$SHARE_PATH\ems_api\data\ems.db-wal") {
        Copy-Item "$SHARE_PATH\ems_api\data\ems.db-wal" "$SHARE_PATH\ems_api\data\$dbBackupName-wal" -ErrorAction Stop
    }
    Write-Ok "DB sauvegardee : $dbBackupName"
} catch {
    Write-ErrMsg "Echec sauvegarde DB : $_"
    $reponse = Read-Host "Continuer sans sauvegarde ? (o/N)"
    if ($reponse -ne "o") { exit 1 }
}

# ----- 2. Copie du code -----
Write-Step "Copie du code dev vers prod"

$folders = @("ems_api", "shared", "ems_client")

# Copier suivi_affaires.html (interface web affaires)
$srcHtml = "$DEV_PATH\suivi_affaires.html"
$dstHtml = "$SHARE_PATH\suivi_affaires.html"
if (Test-Path $srcHtml) {
    Copy-Item $srcHtml $dstHtml -Force
    Write-Ok "suivi_affaires.html copié"
} else {
    Write-WarnMsg "suivi_affaires.html introuvable (ignoré)"
}

# Créer le config.ini serveur si absent (pointe data vers EMS_Distribution)
$serverConfig = "$SHARE_PATH\config.ini"
if (-not (Test-Path $serverConfig)) {
    @"
[server]
url = http://${SERVER_IP}:${SERVER_PORT}

[files]
; Chemin LOCAL sur le serveur vers O:\APPLICATIONS METIER EMS\EMS_Distribution
; Modifier selon le chemin réel sur EMSVMA001 (ex: C:\APPLICATIONS METIER EMS\EMS_Distribution)
data_dir = \\${SERVER_NAME}\APPLICATIONS METIER EMS\EMS_Distribution
"@ | Set-Content $serverConfig -Encoding UTF8
    Write-WarnMsg "config.ini serveur créé : $serverConfig"
    Write-WarnMsg "IMPORTANT : Vérifier et ajuster [files] data_dir dans ce fichier !"
    Write-WarnMsg "            Mettre le chemin LOCAL sur $SERVER_NAME vers EMS_Distribution"
} else {
    Write-Ok "config.ini serveur présent (non écrasé)"
}

# Copier les fichiers Python racine utilisés par le serveur
foreach ($rootFile in @("convertisseurpdf.py")) {
    $srcF = "$DEV_PATH\$rootFile"
    $dstF = "$SHARE_PATH\$rootFile"
    if (Test-Path $srcF) {
        Copy-Item $srcF $dstF -Force
        Write-Ok "$rootFile copié"
    } else {
        Write-WarnMsg "$rootFile introuvable dans le dossier dev (ignoré)"
    }
}

foreach ($folder in $folders) {
    Write-Host "  Copie de $folder ..."
    $src = "$DEV_PATH\$folder"
    $dst = "$SHARE_PATH\$folder"
    
    if (-not (Test-Path $src)) {
        Write-WarnMsg "Dossier dev introuvable : $src (ignore)"
        continue
    }
    
    # /MIR = mirror (synchro), /XD exclut les dossiers cache,
    # /XF exclut les bases et logs (ne JAMAIS ecraser la DB de prod, y compris
    # les fichiers annexes du mode WAL -shm/-wal qui restent ouverts par le
    # service EMS_API tant qu'il tourne : sans cette exclusion, robocopy reste
    # bloque a retenter indefiniment sur un fichier verrouille - /R:3 /W:5
    # fait echouer rapidement au lieu de boucler des heures en silence)
    #
    # /XD exclut aussi les dossiers de DONNEES du serveur (chemins complets,
    # cote dev ET cote serveur) : /MIR supprime sinon tout ce qui n'existe pas
    # en dev, y compris des repertoires entiers quels que soient les filtres
    # /XF -> ems_api\data\backups (sauvegardes quotidiennes), dossiers\,
    # ems.db.bak*, et la sauvegarde ems.db.backup_* creee juste au-dessus ;
    # ems_api\static contient les zips de release publies par publish_release.
    # (updates.json, seul fichier utile de ems_api\data en dev, est gere a part
    # plus bas : copie uniquement s'il est absent du serveur.)
    $xdData = @()
    foreach ($sub in @("data", "static")) {
        $xdData += "$src\$sub"
        $xdData += "$dst\$sub"
    }
    $result = robocopy $src $dst /MIR /XD __pycache__ .venv @xdData /XF *.db *.log *.db-journal *.db-shm *.db-wal /R:3 /W:5 /NJH /NJS /NDL /NFL /NC /NS
    
    # Robocopy renvoie 0-7 = succes, 8+ = erreur
    if ($LASTEXITCODE -ge 8) {
        Write-ErrMsg "Echec copie $folder (exit $LASTEXITCODE)"
        exit 1
    }
}
Write-Ok "Code copie"

# Déployer updates.json uniquement s'il n'existe pas encore sur le serveur
# (évite d'écraser le manifest édité par l'admin lors des releases suivantes)
$srcManifest = "$DEV_PATH\ems_api\data\updates.json"
$dstManifest = "$SHARE_PATH\ems_api\data\updates.json"
if (-not (Test-Path $dstManifest)) {
    if (Test-Path $srcManifest) {
        Copy-Item $srcManifest $dstManifest -Force
        Write-Ok "updates.json déployé (première installation)"
    } else {
        Write-WarnMsg "updates.json introuvable dans le dossier dev - a creer manuellement sur le serveur"
    }
} else {
    Write-Ok "updates.json déjà présent sur le serveur (non écrasé)"
}

# ----- 2b. Installation des dépendances Python sur le serveur -----
Write-Step "Mise a jour des dependances Python"
try {
    Invoke-Command @remoteArgs -ScriptBlock {
        & "C:\EMS\.venv\Scripts\pip.exe" install -r "C:\EMS\requirements.txt" --quiet 2>&1 | Out-Null
    }
    Write-Ok "Dépendances installées (pip install -r requirements.txt)"
} catch {
    Write-WarnMsg "PSRemoting indisponible - installation manuelle requise si nouvelles dépendances :"
    Write-Host '    C:\EMS\.venv\Scripts\pip.exe install -r C:\EMS\requirements.txt' -ForegroundColor White
}

# ----- 3. Redemarrage du service -----
Write-Step "Redemarrage du service sur le serveur"

$redemarre = $false
try {
    Invoke-Command @remoteArgs -ScriptBlock {
        # Tuer tous les python existants
        Get-Process python -ErrorAction SilentlyContinue | Stop-Process -Force
        Start-Sleep -Seconds 2
        
        # Vider le cache Python (pour ne pas executer du vieux bytecode)
        Get-ChildItem -Path "C:\EMS" -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force
        
        # Relancer la tache
        schtasks /run /tn "EMS_API" | Out-Null
    }
    $redemarre = $true
    Write-Ok "Service redemarre via PSRemoting"
} catch {
    Write-WarnMsg "PSRemoting indisponible : $_"
    Write-Host ""
    Write-Host "  Connecte-toi en RDP au serveur et lance manuellement :" -ForegroundColor Yellow
    Write-Host '    Get-Process python | Stop-Process -Force' -ForegroundColor White
    Write-Host '    Get-ChildItem -Path C:\EMS -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force' -ForegroundColor White
    Write-Host '    schtasks /run /tn "EMS_API"' -ForegroundColor White
    Write-Host ""
    Read-Host "Appuie sur Entree quand le service a ete redemarre"
}

# ----- 4. Verification que le serveur repond apres redeploiement -----
Write-Step "Verification du serveur apres redeploiement"

Start-Sleep -Seconds 5  # Laisse le temps a uvicorn de demarrer

$serverOK = $false
$tentatives = 0
while ($tentatives -lt 6 -and -not $serverOK) {
    $tentatives++
    try {
        $null = Invoke-WebRequest "http://${SERVER_IP}:$SERVER_PORT/health" -UseBasicParsing -TimeoutSec 5
        $serverOK = $true
    } catch {
        Write-Host "  Tentative $tentatives/6 : pas encore pret, attente 3s..." -ForegroundColor Gray
        Start-Sleep -Seconds 3
    }
}

if ($serverOK) {
    Write-Ok "Serveur OK (repond sur /health)"
    
    # Test endpoint critique : document.html (pour verifier le bug d'import resolu)
    try {
        $inv = (Invoke-WebRequest "http://${SERVER_IP}:$SERVER_PORT/interventions" -UseBasicParsing -TimeoutSec 10 | ConvertFrom-Json)
        if ($inv.Count -gt 0) {
            $id = $inv[0].id
            $r = Invoke-WebRequest "http://${SERVER_IP}:$SERVER_PORT/interventions/$id/document.html" -UseBasicParsing -TimeoutSec 30
            $ctype = $r.Headers['Content-Type']
            if ($ctype -like "*text/html*") {
                Write-Ok "Endpoint document.html OK (Content-Type: $ctype)"
            } else {
                Write-WarnMsg "Endpoint document.html renvoie un mauvais Content-Type : $ctype"
            }
        }
    } catch {
        Write-WarnMsg "Test document.html echoue (peut etre normal si pas d'intervention) : $_"
    }
    
    Write-Host ""
    Write-Host "  ============================================" -ForegroundColor Green
    Write-Host "    DEPLOIEMENT REUSSI" -ForegroundColor Green
    Write-Host "  ============================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "  DB de prod sauvegardee : $dbBackupName" -ForegroundColor Gray
    Write-Host "  Pour rollback DB (service EMS_API arrete, supprimer d'abord ems.db-wal et ems.db-shm," -ForegroundColor Gray
    Write-Host "  puis copier aussi $dbBackupName-wal vers ems.db-wal s'il existe) :" -ForegroundColor Gray
    Write-Host "    Copy-Item '$SHARE_PATH\ems_api\data\$dbBackupName' '$SHARE_PATH\ems_api\data\ems.db' -Force" -ForegroundColor Gray
    Write-Host ""
    exit 0
    
} else {
    Write-ErrMsg "Serveur ne repond PAS apres redeploiement !"
    Write-Host ""
    Write-Host "  Verifications a faire :" -ForegroundColor Yellow
    Write-Host "    1. RDP sur le serveur" -ForegroundColor White
    Write-Host "    2. Lancer manuellement : C:\EMS\.venv\Scripts\python.exe -m uvicorn ems_api.main:app --port 8765" -ForegroundColor White
    Write-Host "    3. Lire l'erreur affichee" -ForegroundColor White
    Write-Host ""
    Write-Host "  Pour rollback de la DB seulement :" -ForegroundColor Yellow
    Write-Host "    Copy-Item '$SHARE_PATH\ems_api\data\$dbBackupName' '$SHARE_PATH\ems_api\data\ems.db' -Force" -ForegroundColor White
    Write-Host ""
    exit 1
}
