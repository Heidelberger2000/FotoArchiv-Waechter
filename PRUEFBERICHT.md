# Prüfbericht – FotoArchiv Wächter 1.0 (Neuauflage)

**21.12.2026 · Zielsystem: Synology DS1618+, DSM 7, Container Manager**

## Ergebnisse

| Prüfung | Ergebnis |
|---|---|
| Automatisierte Python-Tests | 38/38 bestanden |
| Neuer Protokolltest (API, Anmelderechte, CSRF, Benutzerrollen) | bestanden |
| Dateirechte, Rotation, feste Dateinamen, Schutz vor Symlinks | bestanden |
| Regelmäßige Lebenszeichen, ohne Statusabfragen | bestanden |
| Migration einer vorhandenen Testdatenbank, Standard-Nur-Lese-Modus, alte Versionszeiger ignoriert | bestanden |
| Tatsächlicher Python-Start als nicht-root, Healthcheck | bestanden |
| Zufälliges Initialpasswort und erzwungener Passwortwechsel | bestanden |
| Tatsächlicher Scan zweier isolierter Testbilder | bestanden |
| Einzelne Testreferenz in STDOUT, STDERR, persistenter Logdatei und Admin-API | bestanden |
| Startmarker in beiden getrennten Ausgabekanälen, Scanmeldung und Logdownload | bestanden |
| JavaScript-Syntax aller Dateien | bestanden |
| Statische HTML-ID-, DOM-Referenz- und Ressourcenprüfung | bestanden |
| YAML-Parsing beider Compose-Konfigurationen (CPU-Periode/Quote, Logtreiber, neue Namen) | bestanden |
| Unabhängige technische Review | keine eindeutigen technischen Blocker; Hinweise zur Dokumentation aufgenommen |

Die Regressionstests decken außerdem Benutzerverwaltung, Bildanalyse, Scan-Ziele, Quarantäne-/Wiederherstellungslogik, Generationen, Anmeldeversuchslimits und signierte Updates ab. Testdaten und Testkennwörter sind künstlich und wurden nicht mit echten NAS-Fotos verwendet.

## Testgrenzen und Restrisiken

- Docker/DSM standen in der lokalen Entwicklungsumgebung nicht zur Verfügung. Die Docker-Dateien wurden statisch geprüft; kein echter Image-Build oder Start auf der DS1618+.
- Lokaler Prozessstart und getrennte Aufzeichnung belegen, dass die Anwendung Meldungen an STDOUT und STDERR schreibt. Ob die DSM-Ansicht diese korrekt anzeigt, muss am realen NAS geprüft werden. Dies ist keine Zusicherung über den Synology Container Manager.
- Browser-Rendering war nicht möglich, da die Chromium-Installation der Umgebung unvollständig ist; Design, responsive CSS und HTML/JS wurden statisch geprüft. Keine Screenshot-Abnahme.
- Die Aktualisierung eines echten V3.x-Archivs und der optionale Worker im Container sind nicht live getestet. Die Migration wurde mit einer isolierten Datenbank geprüft. Alte Projekte und Daten unverändert sichern.
- Die separate optionale Quarantäne besitzt einen schreibbaren DSM-Home-Mount. Erst ein unabhängiges Backup und isolierte Testbilder verwenden. Standardmäßig gibt es keinen Worker und die Fotos sind schreibgeschützt.
- Beim erstmaligen Docker-Build werden Basisimage, Python-Abhängigkeiten und BRISQUE-Modell heruntergeladen. Die Analyse selbst läuft lokal.

## Abnahme auf dem NAS

1. Alte Projekte vollständig stoppen, Neuauflage in einem neuen Projektordner bauen.
2. Erstanmeldung und Passwortwechsel; Einstellungen → Protokoll → Testmeldung senden.
3. Im Container Manager → Container → Details → Protokoll des neuen Containers nach derselben Referenz suchen.
4. Bei leeren DSM-Protokollen anhand der INSTALLATION.md mit Docker-CLI und dem unabhängigen Anwendungsprotokoll unterscheiden, an welcher Stelle die Meldungen fehlen.
5. Mit Testordner im Nur-Lese-Modus scannen und den Status prüfen.

## Öffentliche GitHub-Fassung

Persönliche NAS-Pfade und LAN-IP wurden entfernt. Die Compose-Dateien verwenden nun die in .env gesetzten Werte. Der öffentliche Prüf-/Signatur-Schlüssel ist enthalten; der private Schlüssel nicht.

## Nachprüfung: Synology-Protokollkonfiguration

- Beide korrigierten Compose-Dateien wurden erneut mit PyYAML geparst. Ein struktureller Vergleich mit den ursprünglichen Dateien bestätigt: ausschließlich die logging-Blöcke wurden entfernt. Alle CPU-/RAM-Grenzen, Ports, Mounts, Sicherheitseinstellungen, Dienstnamen und Healthchecks bleiben unverändert.
- Die Anwendung und ihre 38 Tests bleiben unverändert. Die Protokollrotation der Anwendung besteht weiter.
- DSM und Docker waren nicht im Prüfkontext verfügbar; Vererbung des tatsächlichen NAS-Logtreibers und Darstellung in DSM sind vor Ort zu bestätigen.
