# Installation auf der Synology – Schritt für Schritt

Du musst nichts herunterladen und nichts bauen. Die NAS holt sich das fertige Programm selbst. Du kopierst nur einen Text in den Container Manager und änderst darin drei Angaben.

Dauer: etwa 10 Minuten.

## Das brauchst du

- Eine Synology mit Intel- oder AMD-Prozessor und DSM 7 (zum Beispiel DS1618+). Geräte mit ARM-Prozessor werden nicht unterstützt.
- Das Paket **Container Manager** (im Paket-Zentrum installieren).
- Deine Fotos im persönlichen Ordner `Photos` (so legt ihn Synology Photos an).
- **Eine Sicherung deiner Fotos**, bevor du Dateien verschiebst.

## Schritt 1: Drei Angaben notieren

| Angabe | Wo du sie findest | Beispiel |
|---|---|---|
| Benutzername | der Name, mit dem du dich an der NAS anmeldest | `anna` |
| Laufwerk | File Station → Rechtsklick auf den Ordner `Photos` → Eigenschaften → „Ort“ | `volume1` |
| IP-Adresse der NAS | Systemsteuerung → Netzwerk → Netzwerkschnittstelle | `192.168.1.20` |

## Schritt 2: Ordner anlegen

1. Öffne die **File Station**.
2. Öffne den Ordner `docker` (er entsteht mit dem Container Manager).
3. Lege darin den Ordner `fotoarchiv-waechter` an.
4. Lege in diesem neuen Ordner noch den Ordner `data` an.

Im Ordner `data` speichert das Programm Konten und Einstellungen.

## Schritt 3: Projekt erstellen

1. Öffne den **Container Manager** → **Projekt** → **Erstellen**.
2. Projektname: `fotoarchiv-waechter`
3. Pfad: den Ordner `docker/fotoarchiv-waechter` auswählen.
4. Quelle: **docker-compose.yml erstellen**.
5. Kopiere den folgenden Text vollständig in das Feld (oben rechts am Kasten ist ein Kopierknopf):

```yaml
# Fertiges Image aus der Registry: diese Datei genügt, kein Quellcode nötig.
# FotoArchiv Wächter: ein Container, zwei unprivilegierte Prozesse.
services:
  fotoarchiv:
    image: ghcr.io/heidelberger2000/fotoarchiv-waechter:latest
    pull_policy: always   # beim Erstellen immer das neueste Image laden
    container_name: fotoarchiv-waechter
    restart: unless-stopped
    stop_grace_period: 60s
    tty: false
    stdin_open: false
    ports:
      - "${FOTO_BIND_IP:-192.168.1.100}:5810:8080"
    environment:
      TZ: Europe/Berlin
      PHOTO_ROOT: /photos
      DATA_ROOT: /data
    volumes:
      - /volume1/homes/DEIN_BENUTZER/Photos:/photos:ro
      # Gated path: inaccessible to the web process; only worker has group 60000.
      # Same DSM home as Photos + existing external quarantine, required for atomare renames.
      - /volume1/homes/DEIN_BENUTZER:/quarantine-private/homearchive:rw
      - ./data:/data
    read_only: true
    tmpfs:
      - /tmp:size=256m
    cap_drop: [ALL]
    cap_add: [CHOWN, SETUID, SETGID]
    security_opt:
      - no-new-privileges:true
    mem_limit: 8g
    cpu_period: 100000
    cpu_quota: 250000
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz',timeout=5).read()"]
      interval: 30s
      timeout: 8s
      retries: 3
      start_period: 90s
    # Kein eigener Logtreiber: Synology-Standard erben.
```

## Schritt 4: Die drei Angaben eintragen

Ändere im eingefügten Text:

| Suche nach | Ersetze durch | Wie oft |
|---|---|---|
| `DEIN_BENUTZER` | deinen Benutzernamen | 2-mal |
| `volume1` | dein Laufwerk (nur falls es anders heißt) | 2-mal |
| `192.168.1.100` | die IP-Adresse deiner NAS | 1-mal |

Die Leerzeichen am Zeilenanfang müssen so bleiben, wie sie sind.

Danach **Weiter** → das Web-Portal nicht aktivieren → **Weiter** → **Fertig**. Die NAS lädt jetzt das Programm herunter. Das dauert einige Minuten.

## Schritt 5: Anmelden

1. Öffne im Browser `http://IP-DEINER-NAS:5810`.
2. Benutzername `admin`, Passwort `admin`.
3. Vergib sofort ein eigenes Passwort mit mindestens 12 Zeichen. Vorher lässt sich nichts anderes tun.

## Schritt 6: Fotos prüfen

1. **Einstellungen → Scanordner** → Ordner wählen → **Scan starten**.
2. Schau dir unter **Identische Dateien** und **Ähnliche Bilder** die Treffer an.

Bis hierhin wird **nichts an deinen Fotos verändert**. Das Programm startet immer im Nur-Lese-Modus.

Wenn du doppelte Dateien aussortieren willst:

1. Sicherung der Fotos prüfen.
2. **Einstellungen → Betriebsmodus → Quarantänemodus** wählen und bestätigen.
3. Dateien auswählen und in die Quarantäne verschieben. Sie werden **nicht gelöscht** und lassen sich wiederherstellen.
4. Danach wieder auf **Nur-Lese** stellen.

### Quarantäne leeren

Die Dateien in der Quarantäne belegen weiterhin Speicherplatz. Wenn du sicher bist, dass du sie nicht mehr brauchst:

1. Quarantänemodus einschalten.
2. Links **Quarantäne** öffnen.
3. Bei einer Datei **Endgültig löschen** wählen, oder oben **Quarantäne leeren** für alle.

**Gelöschte Dateien sind weg** und lassen sich nicht wiederherstellen. Hat deine NAS Snapshots oder eine Sicherung, liegen sie dort noch.

## Neue Version einspielen

- **Kleine Updates:** Einstellungen → Software-Updates → Update-Datei auswählen.
- **Neues Programm-Paket:** Container Manager → Projekt → `fotoarchiv-waechter` → stoppen → Aktion **Erstellen** (neu bauen). Durch `latest` holt die NAS dabei die neueste Version. Der Ordner `data` bleibt erhalten.
- **Welche Version läuft?** Sie steht unten auf der Seite.
- **Lieber bei einer festen Version bleiben?** Ersetze `latest` durch eine Nummer, zum Beispiel `2.1`, und lösche die Zeile `pull_policy`. Alle Versionen stehen unter [Releases](https://github.com/Heidelberger2000/FotoArchiv-Waechter/releases).

## Wenn etwas nicht klappt

| Problem | Lösung |
|---|---|
| Download bricht ab oder „denied“ | Internetverbindung der NAS prüfen. Schreibweise in der Zeile `image:` prüfen. |
| „bind source path does not exist“ | Ein Ordner fehlt oder ist falsch geschrieben: Schritt 1, 2 und 4 prüfen. |
| „cannot assign requested address“ | Die IP-Adresse ist falsch. |
| Seite öffnet sich nicht | Eine Minute warten. Danach Container Manager → Container → Protokoll ansehen. |
| „port is already allocated“ | Port 5810 ist belegt. In der Zeile unter `ports:` `5810` durch `5811` ersetzen und im Browser diesen Port verwenden. |

## Sicherheit

Nutze die Seite nur in deinem Heimnetz. Richte **keine Portweiterleitung** ins Internet ein.
