# FotoArchiv Wächter 2.1 – Einrichtung auf Synology

© 2026 · 26.12.2026

## Schnellinstallation mit fertigem Image

Ohne ZIP und ohne Build. Die NAS lädt das Image selbst herunter.

1. In der File Station einen Projektordner anlegen, zum Beispiel `docker/fotoarchiv-waechter`, und darin den Ordner `data`.
2. Container Manager → Projekt → Erstellen → Projektordner wählen → Quelle „docker-compose.yml erstellen“.
3. Den Inhalt von [docker-compose.synology.yml](docker-compose.synology.yml) einfügen, Pfade und NAS-IP anpassen, Projekt starten.

Neue Version: Projekt stoppen und neu erstellen. Die Datei verwendet `latest` und lädt dabei das neueste Image. Für eine feste Version `latest` durch die Nummer ersetzen und `pull_policy` löschen. Der Ordner `data` bleibt erhalten.

## 1. Vorbereitung und sichere Übernahme

- DS1618+ / DSM 7 / Container Manager; NAS-LAN-IP 192.168.1.100, Port 5810.
- Archiv: `/volume1/homes/DEIN_BENUTZER/Photos`; der vorhandene, externe Quarantäneordner bleibt `/volume1/homes/DEIN_BENUTZER/FotoArchiv-Quarantaene-V3`.
- Fotoarchiv und Quarantäne unabhängig sichern. Laufenden Scan beenden, **alle bisherigen FotoArchiv-Web- und Quarantänecontainer vollständig stoppen**. Keine parallel laufenden Projekte am selben Fotoarchiv oder Datenordner.
- Neue Release in einen neuen Projektordner entpacken. Alte Projekte nicht löschen. Bei Neuinstallation den enthaltenen leeren data-Ordner verwenden.
- Übernahme aus 1.x: bisherigen data-Ordner bei gestopptem Projekt sichern und eine Kopie in den neuen Projektordner übernehmen (Eigentümer/Rechte erhalten, SQLite-Dateien inklusive WAL/SHM). Konten, Index und Quarantänejournal bleiben erhalten; ein neuer Scan ist erforderlich. Früher eingespielte Web-Updates werden nicht übernommen. Den Quarantäneordner nicht verschieben oder umbenennen.
- Nach Wechsel der Installation alte Datenbank nicht zum Bearbeiten neuer Verschiebungen verwenden. Für Rückkehr immer aktuelles Journal sichern und abgleichen.

## 2. Ein Container erstellen / starten

Container Manager → Projekt → Erstellen → Name `fotoarchiv-waechter` → Projektordner → `docker-compose.yml` → bauen und starten. Die YAML enthält **nur einen Dienst**. Der Containername lautet `fotoarchiv-waechter`. Eine zweite Quarantäne-Compose ist nicht nötig.

Die NAS-Adresse kann bei Bedarf in einer lokalen .env-Datei mit `FOTO_BIND_IP=DEINE_NAS_IP` eingestellt werden. Prüfe die Foto- und Home-Mount-Pfade. Der Home-Mount muss derselbe sein, in dem Photos und Quarantäne liegen. Keine breiteren Host-Mounts oder zusätzliche Schreibpfade hinzufügen.

UID/GID werden aus dem Foto-Mount ermittelt. Beide müssen vom Wert 0 verschieden sein; GID 60000 ist als interner Gruppenschutz reserviert. Bei abweichendem Eigentümer RUN_UID/RUN_GID ausdrücklich konfigurieren und die DSM-Rechte prüfen. Der Supervisor startet mit nur CHOWN, SETUID, SETGID; er und beide Dienstprozesse geben diese Privilegien ab. Der Webdienst prüft seinen RO-Mount einschließlich Unter-Mounts und die Sperre des privaten Mount-Pfades. Kann die Trennung nicht verifiziert werden, startet der Webdienst nicht. Bei fehlender Worker-Berechtigung bleibt die Weboberfläche lesend nutzbar und Quarantäne gesperrt.

Ressourcen: beide Prozesse teilen 8 GB RAM und 2,5 CPUs, konfiguriert als CPU-Periode/Quote (keine Dezimal-CPU-Einträge). Es gibt kein Docker-Logging-Override. Die NAS bestimmt den Logtreiber und dessen Aufbewahrung.

## 3. Anmeldung, Scan und Filter

Browser: http://192.168.1.100:5810. Bei Neuinstallation mit Benutzername `admin` und Passwort `admin` anmelden. Sofort ein eigenes Passwort setzen (mindestens 12 Zeichen, wird erzwungen) – bis dahin kann jeder im Netzwerk, der die Seite erreicht, das Konto übernehmen. Bei Übernahme eines eingerichteten Kontos bestehendes Passwort nutzen.

Einstellungen → Scanordner wählen → Scan starten. Unter Identische Dateien steht **Alle Dateiendungen** sowie jede vorhandene Endung der aktuell lebenden Duplikatgruppen zur Auswahl. Die Auswahl filtert Gruppen serverseitig über alle Seiten, nicht nur den sichtbaren Ausschnitt. Bei gemischten Endungen wird die vollständige Gruppe inklusive Behalten-Vorschlag angezeigt. Das verhindert versteckte Referenzdateien. Ein Filter verschiebt keine Dateien.

## 4. Quarantäne per Web-UI (kein erneuter Containerwechsel)

Erst nach unabhängigem, geprüftem Foto-Backup und erfolgreichem Scan.
- Als Administrator Einstellungen → Betriebsmodus → Quarantänemodus.
- Warnung prüfen, Backup ausdrücklich bestätigen und Administratorkennwort erneut eingeben.
- Jede Verschiebung bestätigen; mehrere ausgewählte Dateien werden gemeinsam in einem Dialog bestätigt. Die Datei wird in den bisherigen Ordner `FotoArchiv-Quarantaene-V3` verschoben, nicht überschrieben. Dort bleibt sie, bis sie wiederhergestellt oder ausdrücklich gelöscht wird.
- Quarantäne → **Endgültig löschen** (einzeln) oder **Quarantäne leeren** (alle). Gelöschte Dateien lassen sich nicht wiederherstellen.
- Quarantäne → Wiederherstellen; Originalordner und unveränderte Quarantänedatei müssen verfügbar sein. Nach Wiederherstellung neu scannen.
- Nach Abschluss unter Betriebsmodus auf Nur-Lese stellen. Jeder Containerstart setzt den Modus auf Nur-Lese zurück. Bei fehlendem internen Dienst bleibt der Modus gesperrt.

Die beiden Prozesse laufen im gleichen Container mit der NAS-UID. Nur der Worker hat eine zusätzliche Gruppe (60000), welche die root-eigene Verzeichnissperre zum Home-Schreibmount passieren kann. Der Webdienst sieht nur den RO-Mount und hat keine Zusatzgruppe. Schutzprüfung umfasst Linux-Capabilities, no-new-privileges, nicht-dumpbare Prozesse und Mountflags. Der Worker hat keinen öffentlich erreichbaren Netzwerk-Port; er teilt jedoch die Netzwerk-/PID-Namensräume und die Datenbank mit der Webanwendung. Dieser Prozessschutz ist weniger stark als separate Container. Bei vollständiger Kompromittierung des Webdienstes können gemeinsame Daten und der lokale IPC-Kanal missbraucht werden. Im Worker bleibt der gesamte gemeinsame Home-Mount schreibbar, auch im Nur-Lese-Modus der Anwendung. Dauerhaft gelöscht wird nur auf ausdrückliche Bestätigung und nur aus der Quarantäne. Wer eine physisch vollständig schreibgeschützte Installation benötigt, muss die ältere schreibgeschützte Ein-Container-Konfiguration (Version 1.0) nutzen.

## 5. Protokoll und Abnahme

Container Manager → Container → Details → Protokoll; der neue Webcontainer zeigt beide Prozessausgaben. Die Ausgabe sollte enthalten:
- START (STDOUT) / START (STDERR)
- Schutzprüfung Web: Foto-Mount nur lesbar; privater Schreibpfad gesperrt.
- Schutzprüfung Quarantäne: identisches Archiv; geschützter Schreibpfad erreichbar.
- Interner Quarantänedienst ist bereit.

In Einstellungen → Protokoll den Web-/Quarantänedienst auswählen; Testmeldung senden. Bei leerem DSM-Protokoll funktioniert unabhängig davon das interne Dateiprotokoll. Für Diagnose per SSH:
```bash
sudo docker info --format '{{.LoggingDriver}}'
sudo docker inspect --format '{{.HostConfig.LogConfig.Type}}' fotoarchiv-waechter
sudo docker logs --tail 100 fotoarchiv-waechter
```
Die beiden Treiber sollten übereinstimmen. Auf vielen Synology-Systemen ist der Standard db; keinen eigenen json-file-Block hinzufügen. Keine globale Docker-Konfiguration ändern. Pro Dienst: data/protokoll/web.log bzw. quarantaene.log, jeweils Rotation 1 MiB × 4, Zugriffsrechte 0700 / 0600. Kein Passwort oder Fotopfad im regulären Anwendungslog.

**Vor Nutzung echter Fotos:** Erst mit gesonderten Testkopien den Filter für JPG/MP4, Freigabe, Verschiebung, Wiederherstellung, erneute Sperre und Neustart überprüfen. Das eigentliche Docker-/DSM-Zielsystem wurde nicht live getestet.
