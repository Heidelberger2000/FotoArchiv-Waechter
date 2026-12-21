# Software-Updates in der Weboberfläche – 1.0 (Neuauflage)

Die neue Containerbasis hat **ABI 100** und verlangt Anwendungsupdates, die ausdrücklich für die neue Release-Linie ab 1.0 entwickelt und mit dem vorhandenen vertrauenswürdigen Ed25519-Schlüssel signiert sind. V3.x-Webupdates können nicht auf 1.0 (Neuauflage) installiert werden. Auch das vollständige 1.0-Installations-ZIP ist kein Webupdate.

1. Vor dem Update einen laufenden Scan beenden, data-Ordner bei gestopptem Projekt sichern und wieder starten.
2. Administrator → Einstellungen → Software-Updates → kompatibles signiertes ZIP auswählen und bestätigen.
3. Signatur, exakte Dateiliste, Dateigrößen, SHA-256 und Python-Syntax werden geprüft. Der Webcontainer startet anschließend neu; erneut anmelden.
4. Version und Ergebnisansichten prüfen. Bei Problemen die vorherige kompatible Version wieder aktivieren. Defekte oder veraltete Update-Zeiger der neuen Release-Linie werden beim Start archiviert, sofern der Datenordner schreibbar ist; die eingebaute Basis ist der sichere Rückfall.
5. Ein Software-Rollback setzt keinen Fotovorgang zurück. Die Foto- und Quarantänejournale separat sichern.

Dateien der Docker-Basis, Bibliotheken, Quarantänedienst und Update-Manager selbst müssen weiterhin mittels eines neuen Container-Builds aktualisiert werden. Der Webdienst hat keinen Docker-Socket und keinen automatischen Update-Server. Das Signierwerkzeug tools/create_signed_update.py erwartet einen separat verwahrten privaten Schlüssel; dieser ist **nicht im Paket**. Der öffentliche Schlüssel ist Bestandteil der Basis.

1.0 enthält kein altersbedingt inkompatibles Test-Update. Tests erzeugen temporäre Signierschlüssel ausschließlich im isolierten Testverzeichnis.

Die neue Linie verwendet `active-release-neu-v1.json` und `releases-neu-v1/`. Ältere V3.x-Zeiger und Update-Dateien werden ignoriert.
