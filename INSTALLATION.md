# FotoArchiv Wächter 1.0 (Neuauflage) – Installation auf Synology

Heidelberger2000 · © 2026 · 21.12.2026

## Voraussetzungen

- DS1618+ / DSM 7 / Container Manager; Docker-Compose-Projekt.
- Archiv: `${FOTO_HOME_ROOT}/Photos`.
- NAS-Adresse: `DEINE-NAS-IP`, Host-Port 5810, Container-Port 8080.
- Internet beim ersten Docker-Build; kein Cloud-Zugriff für die Fotoanalyse.
- Freier Platz für Container-Image und Scan-Datenbank. Prüfe vor Schreiboperationen ein unabhängiges Foto-Backup.

## 1. Bisherige Version sicher übernehmen oder neu installieren

1. Laufenden Scan beenden. Bisheriges Projekt vollständig stoppen, **auch den Quarantänedienst**. Das alte Projekt und dessen Daten nicht löschen.
2. ZIP entpacken, Projektordner `FotoArchiv-Waechter-Neu-V1.0` in die Docker-Freigabe kopieren. Die versteckte .dockerignore ebenfalls übertragen.
3. **Neuinstallation:** den enthaltenen leeren data-Ordner verwenden.
4. **Migration:** den kompletten bisherigen data-Ordner bei gestopptem V3.x-Projekt sichern und anschließend als Arbeitskopie in den neuen Projektordner der Neuauflage übernehmen; die bisherige Kopie unverändert behalten. SQLite-Dateien inklusive möglicher WAL/SHM-Dateien konsistent mitkopieren. Rechte/Eigentümer erhalten. Alte V3.x-Webupdates und deren Zeiger werden nicht ausgeführt; die neue Release-Linie verwendet separate Update-Verzeichnisse und ABI 100. Der Scanindex und Journal bleiben erhalten, ein neuer Scan ist erforderlich.
5. Das vorhandene Fotoarchiv und den Quarantäneordner nicht verschieben, löschen oder manuell umbenennen. Die optionale 1.0-Konfiguration verwendet weiterhin `FotoArchiv-Quarantaene-V3` zur Wiederherstellung vorhandener Journaleinträge.

1.0 startet nach Migration einmalig im Nur-Lese-Modus. Kein paralleler Betrieb alter und neuer Quarantänedienste. Für einen Rückweg 1.0 zunächst vollständig stoppen; keine von 1.0 veränderten Fotodateien ohne Abgleich mit der alten Datenbank weiterbearbeiten. Bei einer bereits genutzten 1.0-Quarantäne zuerst das neue Journal sichern und ihre Einträge berücksichtigen; eine alte Datenbank kennt neue Verschiebungen nicht.

## 2. Sicheres Standardprojekt erstellen

Nach Anlegen der .env-Datei: Container Manager → Projekt → Erstellen → Name `fotoarchiv-waechter-neu-v10` → Pfad zum neuen Ordner → dessen `docker-compose.yml` auswählen → bauen und starten.

Die Standarddatei enthält **nur** `fotoarchiv-waechter-neu-v10`, Weboberfläche und Scanner mit dem schreibgeschützten Archiv-Mount. Ressourcen: 8 GB Speicher, 2,5 CPUs (cpu_period: 100000 und cpu_quota: 250000; keine Dezimalzahl in cpus). Der Startprozess ermittelt Eigentümer-UID/GID des Foto-Ordners und wechselt von root zu dieser Kennung. UID und GID dürfen nicht 0 sein. Bei abweichendem Eigentümer sind RUN_UID/RUN_GID ausdrücklich zu konfigurieren; bei einer Migration müssen die Datenbankdateien für den Laufzeitnutzer zugänglich bleiben.

**Vor dem Projektstart:** .env.example als .env kopieren und die Werte `FOTO_BIND_IP` (NAS-LAN-IP) und `FOTO_HOME_ROOT` (absoluter NAS-Home-Pfad, in dem Photos liegt) ändern. Beide Variablen sind erforderlich. Bei der optionalen Quarantäne wird genau dieses Home-Verzeichnis schreibbar eingebunden. Der Port ist an die konfigurierte NAS-LAN-IP gebunden. Kein Portforwarding; .env niemals veröffentlichen.

Bei Build-Problemen: Container-Manager-Protokolle prüfen; offizielle BRISQUE-Modelldateien siehe models/README.txt.

## 3. Erstanmeldung

1. Browser: http://DEINE-NAS-IP:5810
2. Bei einer Neuinstallation im Verzeichnis `data` die Datei `initial-admin-password.txt` lesen, beispielsweise mit dem berechtigten DSM-Datei-/SSH-Zugang. Sie enthält ein einzigartiges zufälliges Initialpasswort, wird mit Dateimodus 0600 angelegt und sollte nicht weitergegeben werden.
3. Mit Benutzer `admin` und diesem Passwort anmelden.
4. Direkt ein neues individuelles Passwort vergeben (mindestens 12 Zeichen). Das Initialpasswort wird ungültig und seine Datei entfernt. Das Initialpasswort nicht als dauerhaftes Passwort behalten.
5. Bei Migration bereits eingerichtetes Konto und bisheriges Passwort verwenden. Ein noch unbeanspruchtes Standardkonto aus V3.0 wird automatisch auf ein zufälliges Passwort umgestellt.

Falls der DSM-Dateimanager die geschützte Datei wegen der Dateirechte nicht zeigt, nutze den berechtigten administrativen SSH-Zugang, z. B. `sudo cat /volumeX/docker/FotoArchiv-Waechter-Neu-V1.0/data/initial-admin-password.txt` – volumeX und tatsächlichen Projektpfad ersetzen. Dateirechte nicht auf alle Benutzer erweitern.

## 4. Protokoll im Container Manager

1. Container Manager → **Container** → `fotoarchiv-waechter-neu-v10` → Details → **Protokoll**. Nicht die Protokollansicht eines alten Containers öffnen.
2. Direkt nach dem Start sollten `FotoArchiv Wächter 1.0: START (STDOUT)` und `START (STDERR)` sichtbar sein. Weitere Meldungen folgen beim Start, beim Scan und im Leerlauf alle 60 Sekunden.
3. In der Weboberfläche als Administrator Einstellungen → **Protokoll** öffnen. „Testmeldung senden“ erzeugt eine zufällige Testreferenz. Nach der Referenz in der DSM-Protokollansicht suchen; sie wird an STDOUT und STDERR gesendet und unabhängig davon ins Dateiprotokoll geschrieben.

Falls DSM leer bleibt, mit berechtigtem administrativem SSH-Zugang folgende Diagnose ausführen:

```bash
sudo docker logs --tail 100 fotoarchiv-waechter-neu-v10
sudo docker info --format '{{.LoggingDriver}}'
sudo docker inspect --format '{{.HostConfig.LogConfig.Type}}' fotoarchiv-waechter-neu-v10
```

Der zweite und der dritte Befehl sollten denselben Logtreiber zeigen. Synology verwendet auf vielen DSM-Systemen den eigenen Treiber `db`; ein explizit gesetzter `json-file`-Treiber kann dort die Anzeige im Container Manager verhindern. Deshalb enthält diese Korrektur **keinen logging-Block** in den Compose-Dateien. Der NAS-Standard wird geerbt. Nicht die globale Docker-Konfiguration ändern.

### Bestehendes Projekt aktualisieren

Vorher einen laufenden Scan beenden, das Projekt stoppen und den Datenordner sichern. Alte Docker-Protokolle bei Bedarf vorher exportieren (sie können beim Neuerstellen verloren gehen). Bei einem vorhandenen Projekt nur den/die `logging:`-Block/Blöcke aus der tatsächlich verwendeten YAML entfernen (oder die passende korrigierte YAML übernehmen), alle lokalen Mounts und die lokale .env-Datei unverändert lassen. Container Manager → Projekt → bestehendes Projekt → Details → YAML-Konfiguration: Änderungen speichern und bereitstellen. Container im bestehenden Projekt aktualisieren/neu erstellen; ein bloßer Neustart ändert den Logtreiber nicht. Nicht die Projektaktion Löschen verwenden. Keine Datenordner, Volumes oder Bilder löschen. Alternativ per SSH aus dem Projektordner mit demselben Projektnamen und derselben Konfigurationsdatei wie bisher: `sudo docker compose up -d --force-recreate` (bei separater Quarantäne-Datei entsprechend `-f docker-compose.quarantine.yml` verwenden; bei älterem DSM ggf. `docker-compose` statt `docker compose`).

Wenn die Protokollansicht trotz identischer Treiber leer bleibt: Testreferenz aus dem Anwendungsprotokoll mit `docker logs` vergleichen und DSM-Version, beide Treiber sowie das Ergebnis festhalten. Der Logtreiber-Fix ist eine plausible Ursache, aber nicht auf dem Zielgerät bestätigt.

Die Anwendung schreibt unter `data/protokoll/web.log` und (nur beim optionalen Dienst) `data/protokoll/quarantaene.log`. Pro Dienst werden 1 MiB pro Datei und drei Sicherungsdateien vorgehalten. Containerprotokolle folgen den Logtreiber- und Aufbewahrungseinstellungen der NAS; die Anwendung erzwingt keine Docker-Rotation. Die geschützte Anwendungsansicht zeigt die letzten 100, 300 oder 1000 Zeilen; der Download enthält die aktuelle Logdatei, ältere Rotationen bleiben im Datenordner. Die Anwendung protokolliert regulär keine Passwörter oder Fotopfade. Nicht alle Docker-/Python-Systemmeldungen sind Teil des Anwendungsprotokolls. Rechte (0700 für den Ordner, 0600 für Dateien) nicht für alle Benutzer öffnen.

## 5. Optional: Quarantänedienst bewusst aktivieren

**Erst nach erfolgreichem Scan im Nur-Lese-Modus und einem unabhängigen, getesteten Backup**.

Die separate Datei `docker-compose.quarantine.yml` enthält dieselbe Webanwendung plus netzwerkisolierten Quarantänedienst. Es gibt keinen Docker-Socket und keinen privilegierten Container. Der Dienst nutzt einen für die Neuauflage eigenen lokalen Socket; ein alter V3.x-Worker wird nicht angesprochen. Ein zusätzlicher rein lesender Photos-Mount dient nur zur Eigentümer-Ermittlung vor der Privilegien-Abgabe. Der zusätzliche Dienst benötigt dennoch einen **schreibbaren Mount des gemeinsamen DSM-Home-Verzeichnisses**, weil nur so Photos und Quarantäne für eine atomare Umbenennung unter demselben Mount liegen. Zwei getrennte Bind-Mounts können atomare Renames verhindern. Dieser Zugriff ist nur in der optionalen Konfiguration vorhanden; der Dienst muss als vertrauenswürdig behandelt werden.

Vorgehen mit Container Manager:
- Standardprojekt stoppen; Sicherung der Daten anlegen.
- Originale `docker-compose.yml` als Sicherung ablegen und die vollständige `docker-compose.quarantine.yml` als `docker-compose.yml` für genau dasselbe Projekt verwenden. Projekt-Konfiguration aktualisieren bzw. Projekt anhand des vorhandenen Ordners neu erstellen, ohne den data-Ordner zu entfernen. Keine zweite parallel laufende Anwendung starten.
- Prüfen, dass Webdienst und `fotoarchiv-quarantaene-neu-v10` laufen und gesund sind.
- Weboberfläche → Einstellungen → Betriebsmodus → Quarantänemodus. Administratorkennwort und Backup-Bestätigung erforderlich.

Alternativ über eine berechtigte Docker-Compose-Shell im Projektverzeichnis (vorheriges Projekt vollständig stoppen, denselben Projektnamen verwenden):
```bash
docker compose -p fotoarchiv-waechter-neu-v10 -f docker-compose.quarantine.yml config --quiet
docker compose -p fotoarchiv-waechter-neu-v10 -f docker-compose.quarantine.yml up -d --build
docker compose -p fotoarchiv-waechter-neu-v10 -f docker-compose.quarantine.yml ps
```

Der Dienst erstellt bei Aktivierung `${FOTO_HOME_ROOT}/FotoArchiv-Quarantaene-V3`, wenn noch nicht vorhanden. Fotos bleiben rückholbar, sofern Originalordner und Quarantänedatei unverändert verfügbar sind. Der Moduswechsel allein entfernt keine Dateien.

**Wichtig:** Im optionalen Container bleibt der Home-Mount schreibbar, auch wenn im Browser Nur-Lese-Modus gewählt wird. Für eine physische Deaktivierung Änderungen im Browser auf Nur-Lese-Modus stellen, Quarantäneprojekt vollständig stoppen und wieder nur die Standard-Konfiguration bereitstellen; nicht mehr benötigten Worker-Container entfernen. Bei CLI-Wechsel kann `--remove-orphans` im exakt gleichen, zuvor kontrollierten Projektnamen veraltete Dienste entfernen. Nicht `down -v` und nicht den data-/Quarantäneordner löschen.

## 6. Abnahme und Betrieb

- Erster Scan: Testordner wählen, Fotoanzahl und Fehlerhinweise prüfen, Fotos vergleichen.
- Nur-Lese-Konfiguration: Quarantänemodus darf sich ohne Worker nicht aktivieren lassen.
- Optionaler Worker: ausschließlich mit einer **separaten Kopie von Testbildern** eine Quarantäne und Rücksicherung ausprobieren; nach der Wiederherstellung neu scannen.
- Containerzustand prüfen. Healthcheck: `curl -f http://DEINE-NAS-IP:5810/healthz` sollte `{"ok":true}` liefern. Kein Login für diese minimale Statusantwort.
- Regelmäßig data-Ordner bei gestopptem Projekt sichern und Fotoarchiv + Quarantäne unabhängig sichern. Quarantäne auf demselben Volume ist kein Backup.
- Vorgaben und Testgrenzen siehe PRUEFBERICHT.md. Kein Docker-Build auf der Ziel-NAS wurde in der Entwicklungsumgebung ausgeführt.
