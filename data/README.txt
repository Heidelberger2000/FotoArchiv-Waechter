Dieser Ordner wird als /data eingebunden. Bei Neuinstallation leer lassen.
Enthält nach dem Start SQLite-Index, Konten, Einstellungen und Quarantänejournal.
initial-admin-password.txt wird bei einer neuen Einrichtung mit Modus 0600
angelegt, nach dem Passwortwechsel entfernt. Nicht veröffentlichen.
Bei Migration den alten data-Ordner NUR bei gestopptem Projekt sicher kopieren,
siehe INSTALLATION.md. Dateien niemals zwischen parallel laufenden Projekten teilen.

Die geschützten Anwendungslogs entstehen unter protokoll/. Dateien werden
automatisch rotiert; Zugriff nur für den berechtigten Benutzer/Administrator.
