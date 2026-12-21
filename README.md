# FotoArchiv Wächter 1.0 (Neuauflage)

**Entwicklung: Heidelberger2000 · © 2026 · Release 21.12.2026**  
Source-Release für Synology DS1618+ · DSM 7 · Container Manager

## Schnellstart

1. Alten Scan beenden und das alte Projekt stoppen. Alte Daten, Fotos und Quarantäne sichern und behalten.
2. ZIP entpacken; den enthaltenen Ordner in die Docker-Freigabe übernehmen.
3. Die Datei .env.example als .env kopieren und die eigene NAS-LAN-IP sowie den Home-Pfad eintragen. Das Archiv liegt im Unterordner Photos. Für eine Neuinstallation den leeren data-Ordner verwenden. Für die Übernahme der bisherigen Benutzer, Cache-Daten und Quarantäne-Historie siehe INSTALLATION.md – Daten nur bei gestoppten Projekten kopieren.
4. Container Manager → Projekt → Erstellen → Name `fotoarchiv-waechter-neu-v10` → Projektordner und vorhandene `docker-compose.yml` auswählen → bauen und starten.
5. http://DEINE-NAS-IP:5810 aufrufen. Bei einer Neuinstallation: Benutzername **admin**, zufälliges Initialpasswort aus `data/initial-admin-password.txt` lesen (nur über den vertrauenswürdigen DSM-/SSH-Zugang). Unmittelbar ein individuelles Passwort mit mindestens 12 Zeichen setzen.
6. Einstellungen → Scanordner → gezielte Auswahl speichern → Scan starten.

**Standardmäßig ist ausschließlich die schreibgeschützte Webanwendung installiert.** Die separate Docker-Konfiguration für den Quarantänedienst muss ausdrücklich eingerichtet werden; bis dahin sind alle Schreibaktionen gesperrt. Siehe INSTALLATION.md.

## Neu in Version 1.0

- Eigenständige neue Release-Linie, kein Update auf V3.x. Neue Container- und Image-Namen.
- Synology-Protokoll: unbuffered Python, Standard-Logtreiber des Container Managers (bei vielen Synology-Systemen db), eigene Start-/Testmeldungen für STDOUT und STDERR sowie Lebenszeichen alle 60 Sekunden.
- Unabhängige, private Protokolldateien mit Rotation und Administratoransicht unter Einstellungen → Protokoll; Filter, Download und Testmeldung.
- Ganzzahlige CPU-Grenzen (CPU-Periode/Quote statt cpus: 2.5).

## Beibehaltene Funktionen

- Scan-Generationen verhindern, dass alte Browser-Bestätigungen nach Änderungen oder Neu-Scans eine andere Datei verschieben.
- Individuelles Initialpasswort, das nach der Änderung entfernt wird; erzwungener Passwortwechsel und getrennte Anmeldeversuchslimits.
- Sichtbare Scanordner und eindeutige Auswahl: ganzes Archiv oder ausgewählte Unterordner.
- Abgesicherter Fallback bei defekten Update-Zeigern, neue ABI 100 für zukünftige signierte Updates.
- Healthchecks, rotierende Anwendungslogs, reduzierte Start-Capabilities und Standardkonfiguration ohne Schreibdienst.
- Überarbeitetes responsives Dashboard, einklappbare Navigation, größere Fotos, direkter Vergleich, Hell-/Dunkelmodus, klare Aktionszustände.
- Bestehende SHA-256-, Ähnlichkeits-, BRISQUE-, EXIF-, WhatsApp-, Benutzerverwaltungs- und CSV-Funktionen bleiben erhalten.

## Protokoll prüfen

Als Administrator in Einstellungen → Protokoll die Testmeldung senden. Die Referenz unter Container Manager → Container → Details → Protokoll des Containers `fotoarchiv-waechter-neu-v10` suchen. Falls DSM weiterhin leer bleibt, prüfe, ob der Container den Standard-Logtreiber des Synology-Daemons verwendet. Ältere Fassungen erzwangen json-file; bei Synology kann dies die DSM-Protokollanzeige verhindern. Die korrigierten Compose-Dateien überschreiben den Logtreiber nicht. Bestehende Container müssen nach der Änderung neu erstellt werden, nicht nur neu gestartet. Die Anwendung zeigt unabhängig davon ihre eigene Logdatei an. Diagnose mit Docker-CLI siehe INSTALLATION.md. Die DSM-Oberfläche selbst wurde nicht auf der NAS getestet.

## Grenzen

Die Webanwendung bindet Fotos ausschließlich lesend ein. Der **optionale** Offline-Quarantänedienst benötigt für atomare Umbenennungen einen gemeinsamen Dateisystem-Mount mit Photos und Quarantäne; deshalb bindet die optionale Konfiguration weiterhin das DSM-Home-Verzeichnis schreibbar ein. Im Nur-Lese-Standard läuft dieser Dienst nicht. Im Opt-in-Betrieb ist die Modus-Sperre serverseitig, keine dynamisch geänderte Docker-Mount-Berechtigung. Quarantäne ist kein unabhängiges Backup.

Betrieb nur im vertrauenswürdigen LAN, **kein Portforwarding**. HTTP ist unverschlüsselt; für andere Netze ist eine abgesicherte HTTPS-/VPN-Lösung erforderlich. NAS-IP und Home-Pfad sind in der lokalen .env-Datei zwingend zu konfigurieren; keine persönlichen .env-Dateien veröffentlichen.

Die Software ist als vollständiger Quellcode mit Docker-Build-Konfiguration, nicht als vorgebautes Image, enthalten. Der Build benötigt Internet für das Basisimage, Python-Abhängigkeiten und das BRISQUE-Modell. Die lokale Analyse verwendet keine Cloud.

**Weitere Informationen:** INSTALLATION.md · BEDIENUNG.md · UPDATES.md · CHANGELOG.md · PRUEFBERICHT.md

## Lizenz

Der Projektquellcode steht unter der GNU General Public License v3.0 (GPL-3.0-only). Siehe LICENSE. Abhängigkeiten, Docker-Basisimage und das separat bezogene BRISQUE-Modell unterliegen ihren jeweiligen Lizenzen.
