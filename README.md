# FotoArchiv Wächter 2.1 – Ein-Container-Ausgabe

© 2026 · 26.12.2026  
Synology DS1618+ / DSM 7 · Container Manager · lokale Weboberfläche

**Neu hier? [Installation auf der Synology – Schritt für Schritt](ANLEITUNG-SYNOLOGY.md)**

## Funktionen

- Ein Docker-Container, zwei unprivilegierte Prozesse, eine Weboberfläche im Stil von Synology Photos.
- Exakte und ähnliche Duplikate finden, Fotoqualität bewerten, Vergleiche und CSV-Export.
- Dateien einzeln oder per Mehrfachauswahl in die Quarantäne verschieben, wiederherstellen oder dort endgültig löschen.
- Nur-Lese-Modus beim ersten Start und nach jedem Container-Neustart.
- Benutzerrollen, Protokolle und signierte Software-Updates in der Weboberfläche.

## Installation

1. Alte Projekte (einschließlich alter Quarantänedienste) stoppen und Fotoarchiv + Datenbank unabhängig sichern. Neuen Projektordner verwenden.
2. ZIP vollständig entpacken; Docker-Konfiguration und lokalen Pfad/IP überprüfen. Bei Migration Datenkopie wie in INSTALLATION.md übernehmen.
3. Container Manager → Projekt → Erstellen → Name `fotoarchiv-waechter` → `docker-compose.yml` aus dem neuen Ordner auswählen und bauen/starten.
4. Öffne http://192.168.1.100:5810. Bei frischer Installation mit Benutzer `admin` und Passwort `admin` anmelden und sofort ein eigenes Passwort setzen (wird erzwungen); bei Migration vorhandenes Konto verwenden.
5. Als Administrator Einstellungen → Scanordner → Scan starten. Unter Identische Dateien die Dateiendung wählen.
6. Nur bei geprüftem Backup in Einstellungen → Betriebsmodus → Quarantänemodus wechseln. Administratorkennwort und Backup-Bestätigung erforderlich. Nach Abschluss wieder auf Nur-Lese stellen.

## Sicherheit und Grenzen

Die Webanwendung hat einen schreibgeschützten Foto-Mount; der Worker verwendet einen zweiten, durch eine root-eigene Verzeichnissperre mit eigener Ergänzungsgruppe geschützten Schreibpfad. PID 1 und beide Prozesse laufen nach der Startphase ohne root und ohne effektive/erlaubte Linux-Capabilities. Der Start überprüft den RO-Mount inklusive Unter-Mounts, die Pfadtrennung, Identität, Gruppenzuordnung und Prozessschutz. Fehler sperren den Schreibzugriff bzw. verhindern einen unsicheren Webstart. Der Worker nimmt nur Anfragen über ein privates, anonymes Unix-Socketpaar entgegen. Er verwendet die bisherigen journalisierten atomaren Verschiebungen ohne Überschreiben Endgültig löschen kann er nur selbst verschobene, unveränderte Dateien in der Quarantäne, nach Bestätigung durch einen Administrator.

**Keine Gleichwertigkeit mit zwei getrennten Containern:** Prozesse teilen dieselbe NAS-UID, Datenbank, den privaten IPC-Kanal und Netzwerk-/PID-Namensräume. Die Webanwendung kann aufgrund gemeinsamer Anwendungsdaten und des IPC-Kanals bei einer vollständigen Kompromittierung den Worker missbrauchen; die Dateisystem-Sperre verhindert den direkten Zugriff über den vorgesehenen Schreibpfad, aber ist keine eigenständige Sicherheitsdomäne. Der Worker kann im eingebundenen DSM-Home schreiben, weil für atomare Umbenennung Photos und der bestehende Quarantäneordner einen gemeinsamen Mount benötigen. Es gibt keinen Docker-Socket, keinen privilegierten Container und keine Host-Admin-Funktionen. Ein Backup bleibt zwingend. Für maximale Isolation bleibt die bisherige Zwei-Container-Installation die strengere Option.

HTTP nur im vertrauenswürdigen LAN, keine Portweiterleitung. Der Container-Build benötigt Internet. Kein Live-Docker-/DSM-Test in der Entwicklungsumgebung.

Weitere Informationen: INSTALLATION.md · BEDIENUNG.md · UPDATES.md · CHANGELOG.md

## Lizenz

GPL-3.0; siehe LICENSE. Drittanbieter-Abhängigkeiten unter ihren jeweiligen Lizenzen.
