# Software-Updates in der Weboberfläche

Die Containerbasis 2.0 hat **ABI 200**. Sie nimmt nur Updates an, die für diese ABI gebaut, mit dem zum Image gehörenden Ed25519-Schlüssel signiert und neuer als die aktive Version sind.

## Update einspielen

1. Laufenden Scan beenden und den data-Ordner bei gestopptem Projekt sichern.
2. Einstellungen → Software-Updates → signiertes ZIP auswählen und bestätigen.
3. Signatur, Dateiliste, Größen, SHA-256 und Python-Syntax werden geprüft. Danach Neustart und neue Anmeldung.
4. Bei Problemen die vorherige Version wieder aktivieren. Ein Rollback setzt keine Fotovorgänge zurück.

## Update bauen (Entwicklung)

    python tools/web_update_bauen.py 2.0.1

Das Paket entsteht in `../release/`. Der private Schlüssel liegt in `../Schluessel/`, außerhalb des Quellordners; er gehört in kein ZIP, Image oder Repository.

Per Web-Update änderbar sind nur die in `update_manager.FILES` aufgeführten Dateien. Alles andere (Dockerfile, Bibliotheken, Quarantänedienst, Supervisor, Update-Manager) braucht ein neues Image.
